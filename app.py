"""
API Flask do sistema de gestão escolar.

Perfis: administrador (acesso total), secretaria (cadastros e documentos),
coordenador (parte pedagógica: notas, faltas, atividades), professor e aluno.
"""

import base64
import binascii
import hashlib
import hmac
import logging
import secrets
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import Flask, Response, g, jsonify, request, send_from_directory
from flask_cors import CORS
from flask_jwt_extended import JWTManager, create_access_token, get_jwt, jwt_required
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

import config
from banco_dados import BancoDados, ErroNegocio, ErroPendencias, EXIBICOES_SITE, PAPEIS_STAFF, validar_senha
from calendario import eh_dia_util, feriados_nacionais  # noqa: F401
from academico import PARENTESCOS
import envio

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

logging.basicConfig(level=getattr(logging, config.LOG_LEVEL, logging.INFO), format=config.LOG_FORMAT)
log = logging.getLogger('escola')

if config.PRODUCTION:
    config.validar_configuracao_producao()

# ===== PERFIS =====
STAFF = PAPEIS_STAFF                       # administrador, secretaria, coordenador
ADMIN = ('administrador',)
GESTAO = ('administrador', 'secretaria')   # cadastros e arquivo morto
PEDAGOGICO = ('administrador', 'coordenador')
TODOS = STAFF + ('professor', 'aluno')


# ===== APLICAÇÃO =====

app = Flask(__name__, static_folder=None)
app.secret_key = config.SECRET_KEY
app.config['MAX_CONTENT_LENGTH'] = 4 * 1024 * 1024
app.config['JWT_SECRET_KEY'] = config.JWT_SECRET_KEY
app.config['JWT_ACCESS_TOKEN_EXPIRES'] = timedelta(seconds=config.JWT_ACCESS_TOKEN_EXPIRES)
if config.PRODUCTION:
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

CORS(app, resources={'/api/*': {
    'origins': config.CORS_ORIGINS,
    'methods': ['GET', 'POST', 'PUT', 'DELETE', 'OPTIONS'],
    'allow_headers': ['Content-Type', 'Authorization'],
    'supports_credentials': config.CORS_ALLOW_CREDENTIALS,
}})
jwt = JWTManager(app)

db = BancoDados(config.DATABASE_PATH)
try:
    db.garantir_administrador_inicial(config.ADMIN_EMAIL, config.ADMIN_PASSWORD)
except ErroNegocio:
    pass  # outro worker criou o administrador ao mesmo tempo
if config.ADMIN_REDEFINIR_SENHA:
    try:
        _admin_id = db.redefinir_administrador(config.ADMIN_EMAIL, config.ADMIN_PASSWORD)
        db.registrar_auditoria('sistema', None, 'redefinir_admin', 'usuarios', _admin_id,
                               'ADMIN_REDEFINIR_SENHA no ambiente', '')
        log.warning('Senha do administrador %s redefinida por ADMIN_REDEFINIR_SENHA. '
                    'Apague essa variável no Render depois de entrar.', config.ADMIN_EMAIL)
    except Exception:  # outro worker pode estar fazendo o mesmo; o app sobe de qualquer jeito
        log.exception('Não foi possível redefinir o administrador')


@app.after_request
def cabecalhos_seguranca(resposta):
    resposta.headers['X-Content-Type-Options'] = 'nosniff'
    resposta.headers['X-Frame-Options'] = 'DENY'
    resposta.headers['Referrer-Policy'] = 'same-origin'
    resposta.headers['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
    # As páginas ainda usam scripts e onclick embutidos, por isso 'unsafe-inline' em script-src.
    # Mesmo assim a política impede carregar scripts de outros domínios e enviar dados para fora.
    resposta.headers['Content-Security-Policy'] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob: https:; font-src 'self' data:; connect-src 'self'; "
        "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")
    if request.path.startswith('/api/'):
        if 'Cache-Control' not in resposta.headers:
            resposta.headers['Cache-Control'] = 'no-store'
    elif resposta.status_code == 200 and not request.path.startswith('/fotos_alunos/'):
        # Arquivos do site: fotos ficam guardadas no navegador por 7 dias, CSS/JS por 1 hora;
        # as páginas sempre conferem se há versão nova (mudanças aparecem na hora).
        extensao = os.path.splitext(request.path)[1].lower()
        if extensao in ('.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.ico'):
            resposta.headers['Cache-Control'] = 'public, max-age=604800'
        elif extensao in ('.css', '.js'):
            resposta.headers['Cache-Control'] = 'public, max-age=3600'
        else:
            resposta.headers['Cache-Control'] = 'no-cache'
    if config.PRODUCTION:
        resposta.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'
    return resposta


# ===== JWT =====

@jwt.token_in_blocklist_loader
def token_revogado(_cabecalho, payload):
    return db.token_revogado(payload['jti'])


@jwt.unauthorized_loader
def sem_token(_motivo):
    return jsonify({'erro': 'Autenticação necessária'}), 401


@jwt.invalid_token_loader
def token_invalido(_motivo):
    return jsonify({'erro': 'Token inválido'}), 401


@jwt.expired_token_loader
def token_expirado(_cabecalho, _payload):
    return jsonify({'erro': 'Sessão expirada. Faça login novamente'}), 401


@jwt.revoked_token_loader
def token_foi_revogado(_cabecalho, _payload):
    return jsonify({'erro': 'Sessão encerrada. Faça login novamente'}), 401


def erro(mensagem, status=400):
    return jsonify({'erro': mensagem}), status


def usuario_atual():
    claims = get_jwt()
    return {'tipo': claims.get('tipo'), 'id': claims.get('uid'), 'nome': claims.get('nome')}


def requer_papel(*papeis):
    """Exige login e um dos perfis informados; confirma que a conta ainda existe."""
    def decorador(funcao):
        @wraps(funcao)
        def wrapper(*args, **kwargs):
            usuario = usuario_atual()
            if usuario['tipo'] not in papeis:
                return erro('Acesso negado', 403)
            if not db.usuario_existe(usuario['tipo'], usuario['id']):
                return erro('Conta inexistente ou desativada', 401)
            g.usuario = usuario
            return funcao(*args, **kwargs)
        return jwt_required()(wrapper)
    return decorador


def auditar(acao, entidade='', entidade_id=None, detalhes=''):
    usuario = getattr(g, 'usuario', None) or {}
    db.registrar_auditoria(usuario.get('tipo'), usuario.get('id'), acao, entidade, entidade_id,
                           detalhes, request.remote_addr or '')


# ===== VALIDAÇÃO DE ENTRADA =====

def corpo_json():
    dados = request.get_json(silent=True)
    if not isinstance(dados, dict):
        raise ErroNegocio('Corpo da requisição inválido (JSON esperado)')
    return dados


def texto(dados, campo, maximo=200, obrigatorio=False, rotulo=None):
    valor = dados.get(campo)
    valor = '' if valor is None else str(valor).strip()
    if obrigatorio and not valor:
        raise ErroNegocio(f'{rotulo or campo} é obrigatório')
    if len(valor) > maximo:
        raise ErroNegocio(f'{rotulo or campo} excede {maximo} caracteres')
    return valor


def inteiro(valor, rotulo):
    try:
        return int(valor)
    except (TypeError, ValueError):
        raise ErroNegocio(f'{rotulo} inválido')


def data_iso(valor, rotulo, obrigatorio=False):
    valor = '' if valor is None else str(valor).strip()
    if not valor:
        if obrigatorio:
            raise ErroNegocio(f'{rotulo} é obrigatória')
        return ''
    try:
        datetime.strptime(valor, '%Y-%m-%d')
    except ValueError:
        raise ErroNegocio(f'{rotulo} inválida (use AAAA-MM-DD)')
    return valor


def exibicao_site(valor):
    valor = str(valor or '').strip()
    if valor not in EXIBICOES_SITE:
        raise ErroNegocio('Opção de exibição no site inválida')
    return valor


def email_valido(valor, obrigatorio=True):
    if not valor:
        if obrigatorio:
            raise ErroNegocio('Email é obrigatório')
        return ''
    if not re.match(config.EMAIL_REGEX, valor):
        raise ErroNegocio('Email inválido')
    return valor.lower()


def cpf_formatado(valor, obrigatorio=False, rotulo='CPF'):
    digitos = re.sub(r'\D', '', valor or '')
    if not digitos:
        if obrigatorio:
            raise ErroNegocio(f'{rotulo} é obrigatório')
        return ''
    if len(digitos) != 11:
        raise ErroNegocio(f'{rotulo} deve ter 11 dígitos')
    return f'{digitos[:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:]}'


def nota_valida(valor, rotulo):
    if valor in (None, ''):
        return None
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        raise ErroNegocio(f'{rotulo} inválida')
    if numero != numero or not (config.NOTA_MINIMA <= numero <= config.NOTA_MAXIMA):
        raise ErroNegocio(f'{rotulo} deve estar entre {config.NOTA_MINIMA} e {config.NOTA_MAXIMA}')
    return numero


def booleano(valor):
    if isinstance(valor, str):
        return valor.strip().lower() not in ('false', '0', 'nao', 'não', 'falta', '')
    return bool(valor)


_ASSINATURAS_IMAGEM = ((b'\x89PNG\r\n\x1a\n', 'png'), (b'\xff\xd8\xff', 'jpg'))


def salvar_foto(foto_base64):
    """Valida (tipo e tamanho) e grava a foto com nome aleatório. Retorna o nome do arquivo."""
    conteudo = foto_base64.split(',', 1)[1] if foto_base64.startswith('data:') else foto_base64
    try:
        binario = base64.b64decode(conteudo, validate=True)
    except (binascii.Error, ValueError):
        raise ErroNegocio('Foto inválida')
    if len(binario) > config.FOTO_MAX_BYTES:
        raise ErroNegocio('Foto muito grande (máximo 2 MB)')
    extensao = next((ext for assinatura, ext in _ASSINATURAS_IMAGEM if binario.startswith(assinatura)), None)
    if not extensao:
        raise ErroNegocio('A foto deve ser PNG ou JPEG')
    nome = f'{uuid.uuid4().hex}.{extensao}'
    # Gravada no banco: o disco do servidor (Render) é apagado a cada reinício
    db.salvar_arquivo(nome, 'image/png' if extensao == 'png' else 'image/jpeg', binario)
    return nome


# ===== REGRAS DE ACESSO A DADOS =====

def pode_acessar_serie(usuario, serie_id):
    if usuario['tipo'] in STAFF:
        return True
    if usuario['tipo'] == 'professor':
        return db.professor_pode_acessar_turma(usuario['id'], serie_id)
    if usuario['tipo'] == 'aluno':
        return db.aluno_pode_acessar_turma(usuario['id'], serie_id)
    return False


def pode_acessar_aluno(usuario, aluno):
    if usuario['tipo'] == 'aluno':
        return usuario['id'] == aluno['id']
    return pode_acessar_serie(usuario, aluno['serie_id'])


def ano_do_filtro(aluno):
    """Ano letivo pedido em ?ano_letivo_id (um id ou 'todos'); por padrão, o da turma atual do aluno."""
    valor = request.args.get('ano_letivo_id')
    if valor == 'todos':
        return None
    if valor:
        ano = db.obter_ano_letivo(inteiro(valor, 'Ano letivo'))
        if not ano:
            raise ErroNegocio('Ano letivo não encontrado')
        return ano
    turma = db.obter_serie_por_id(aluno['serie_id'])
    return db.obter_ano_letivo(turma['ano_letivo_id']) if turma and turma['ano_letivo_id'] else None


def bloqueio_lancamento(serie_id, bimestre=None, data=None):
    """Impede lançamentos fora de hora. Ano encerrado/não iniciado: só o administrador lança.
    Prazo do bimestre: vale apenas para professores (coordenação e administração corrigem a qualquer momento)."""
    usuario = g.usuario
    if usuario['tipo'] == 'administrador':
        return None
    mensagem = db.lancamento_permitido(serie_id)
    if not mensagem and usuario['tipo'] == 'professor':
        mensagem = db.verificar_prazo(usuario['id'], serie_id, bimestre, data)
    return erro(mensagem, 409) if mensagem else None


def aluno_ou_404(aluno_id):
    aluno = db.obter_aluno_por_id(aluno_id)
    if not aluno:
        raise ErroNegocio('Aluno não encontrado')
    return aluno


# ===== TRATAMENTO DE ERROS =====

@app.errorhandler(ErroPendencias)
def tratar_pendencias(e):
    return jsonify({'erro': str(e), 'pendencias': e.pendencias}), 409


@app.errorhandler(ErroNegocio)
def tratar_erro_negocio(e):
    return erro(str(e), 400)


@app.errorhandler(HTTPException)
def tratar_http(e):
    if e.code == 404 and _e_pagina_do_site():
        return pagina_nao_encontrada()
    mensagens = {404: 'Rota não encontrada', 405: 'Método não permitido',
                 413: 'Requisição muito grande', 429: 'Muitas requisições'}
    return erro(mensagens.get(e.code, e.description), e.code)


@app.errorhandler(Exception)
def tratar_excecao(e):
    log.exception('Erro não tratado em %s %s', request.method, request.path)
    return erro('Erro interno do servidor', 500)


# ===== ARQUIVOS ESTÁTICOS =====

EXTENSOES_PUBLICAS = {'.html', '.css', '.js', '.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.ico'}


@app.route('/')
def index():
    return send_from_directory(BASE_DIR, 'index.html')


@app.route('/login', methods=['GET'])
def tela_login():
    return send_from_directory(BASE_DIR, 'login.html')


# Páginas públicas do site, na ordem do menu (usadas no sitemap.xml)
PAGINAS_SITE = ('', 'sobre.html', 'galeria.html', 'eventos.html', 'equipe.html', 'contato.html')


def _e_pagina_do_site():
    """Endereços fora da API e das fotos protegidas: quem abre é uma pessoa no navegador."""
    return not request.path.startswith(('/api/', '/fotos_alunos/'))


def pagina_nao_encontrada():
    resposta = send_from_directory(BASE_DIR, '404.html')
    resposta.status_code = 404
    return resposta


@app.route('/robots.txt')
def robots_txt():
    corpo = ('User-agent: *\n'
             'Disallow: /api/\n'
             'Disallow: /login.html\n'
             'Disallow: /painel-admin.html\n'
             'Disallow: /aluno-dashboard.html\n'
             'Disallow: /diario.html\n'
             'Disallow: /agenda.html\n'
             'Disallow: /documento.html\n'
             f'Sitemap: {request.url_root}sitemap.xml\n')
    return Response(corpo, mimetype='text/plain')


@app.route('/sitemap.xml')
def sitemap_xml():
    urls = ''.join(f'  <url><loc>{request.url_root}{pagina}</loc></url>\n' for pagina in PAGINAS_SITE)
    corpo = ('<?xml version="1.0" encoding="UTF-8"?>\n'
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + urls + '</urlset>\n')
    return Response(corpo, mimetype='application/xml')


@app.route('/<path:filename>')
def servir_arquivo_estatico(filename):
    partes = filename.replace('\\', '/').split('/')
    extensao = os.path.splitext(filename)[1].lower()
    if (extensao not in EXTENSOES_PUBLICAS or any(p.startswith('.') for p in partes)
            or (len(partes) > 1 and partes[0] != 'imagens')):
        return pagina_nao_encontrada() if _e_pagina_do_site() else erro('Rota não encontrada', 404)
    return send_from_directory(BASE_DIR, filename)


_NOME_FOTO = re.compile(r'^[0-9a-f]{32}\.(png|jpg)$')


@app.route('/fotos_alunos/<path:filename>')
@requer_papel(*TODOS)
def servir_foto(filename):
    """Fotos de alunos (menores de idade): só para quem pode ver o cadastro do aluno."""
    if not _NOME_FOTO.match(filename):
        return erro('Arquivo não encontrado', 404)
    aluno = db.obter_aluno_por_foto(filename)
    if not aluno or not pode_acessar_aluno(g.usuario, aluno):
        return erro('Arquivo não encontrado', 404)
    arquivo = db.obter_arquivo(filename)
    if arquivo:
        resposta = Response(arquivo['conteudo'], mimetype=arquivo['tipo'])
    elif os.path.isfile(os.path.join(config.FOTOS_DIR, filename)):  # fotos antigas, gravadas em disco
        resposta = send_from_directory(config.FOTOS_DIR, filename)
    else:
        return erro('Arquivo não encontrado', 404)
    resposta.headers['Cache-Control'] = 'private, max-age=3600'
    return resposta


# ===== SAÚDE E CÓPIA DE SEGURANÇA =====

@app.route('/api/health', methods=['GET'])
def health():
    """Usado pelo Render (Health Check Path) e para conferir qual banco está em uso."""
    banco = 'postgresql' if db.usar_postgresql else 'sqlite'
    try:
        db.verificar_conexao()
    except Exception:  # noqa: BLE001
        log.exception('Health check: banco indisponível')
        return jsonify({'status': 'erro', 'banco': banco}), 503
    return jsonify({'status': 'ok', 'banco': banco, 'producao': config.PRODUCTION,
                    'persistente': db.usar_postgresql}), 200


@app.route('/api/backup', methods=['GET'])
@requer_papel(*ADMIN)
def exportar_backup():
    """Exporta todos os dados (sem senhas) em JSON para o administrador guardar fora do servidor."""
    dados = db.exportar_dados()
    auditar('exportar_backup', '', None, f'{sum(len(v) for v in dados.values())} registros')
    momento = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
    resposta = jsonify({'gerado_em': momento, 'banco': 'postgresql' if db.usar_postgresql else 'sqlite',
                        'tabelas': dados})
    resposta.headers['Content-Disposition'] = f'attachment; filename=backup-letras-e-cores-{momento}.json'
    return resposta


# ===== AUTENTICAÇÃO =====

def emitir_token(tipo, usuario_id, nome):
    return create_access_token(identity=f'{tipo}:{usuario_id}',
                               additional_claims={'tipo': tipo, 'uid': usuario_id, 'nome': nome})


@app.route('/api/login', methods=['POST'])
def login():
    dados = corpo_json()
    tipo = texto(dados, 'tipo_usuario', 30).lower()
    tipo = 'administrador' if tipo == 'admin' else tipo
    email = texto(dados, 'email', 150).lower()
    matricula = texto(dados, 'matricula', 30)
    senha = texto(dados, 'senha', 128)

    if not senha:
        return erro('Senha é obrigatória')
    if tipo not in TODOS:
        return erro('Tipo de usuário inválido')
    identificador = matricula if (tipo == 'aluno' and matricula) else email
    if not identificador:
        return erro('Matrícula é obrigatória' if tipo == 'aluno' else 'Email é obrigatório')

    chave = f'{request.remote_addr}|{tipo}|{identificador.lower()}'
    espera = db.segundos_bloqueio_login(chave)
    if espera:
        return erro(f'Muitas tentativas. Tente novamente em {espera // 60 + 1} minuto(s)', 429)

    resposta = None
    if tipo in STAFF:
        usuario = db.verificar_login_usuario(email, senha)
        if usuario:
            tipo = usuario['papel']
            resposta = {'id': usuario['id'], 'nome': usuario['nome'], 'tipo': tipo}
    elif tipo == 'professor':
        professor = db.verificar_login_professor_com_turmas(email, senha)
        if professor:
            resposta = {'id': professor['id'], 'nome': professor['nome'], 'tipo': 'professor',
                        'turmas': professor['turmas']}
    else:
        aluno = (db.verificar_login_aluno_por_matricula(matricula, senha) if matricula
                 else db.verificar_login_aluno(email, senha))
        if aluno:
            resposta = {'id': aluno['id'], 'nome': aluno['nome'], 'tipo': 'aluno',
                        'matricula': aluno['matricula'], 'serie_id': aluno['serie_id'],
                        'serie_nome': aluno['serie_nome']}

    if not resposta:
        db.registrar_falha_login(chave, config.LOGIN_MAX_FALHAS, config.LOGIN_BLOQUEIO_MINUTOS)
        db.registrar_auditoria(tipo, None, 'login_falhou', 'login', identificador[:60], '',
                               request.remote_addr or '')
        return erro('Credenciais inválidas', 401)

    db.limpar_falhas_login(chave)
    db.registrar_auditoria(resposta['tipo'], resposta['id'], 'login', '', None, '', request.remote_addr or '')
    resposta.update({'sucesso': True,
                     'access_token': emitir_token(resposta['tipo'], resposta['id'], resposta['nome'])})
    return jsonify(resposta), 200


# ===== RECUPERAÇÃO DE SENHA ("Esqueceu sua senha?") =====

_RESPOSTA_RECUPERACAO = {
    'email': 'Se os dados estiverem cadastrados, enviamos um código para o email da conta.',
    'celular': 'Se os dados estiverem cadastrados, enviamos um código por SMS para o celular da conta.',
}


def _hash_codigo(tipo, usuario_id, codigo):
    mensagem = f'{tipo}:{usuario_id}:{codigo}'.encode()
    return hmac.new(config.SECRET_KEY.encode(), mensagem, hashlib.sha256).hexdigest()


def _identificacao_recuperacao(dados):
    tipo = texto(dados, 'tipo_usuario', 30).lower()
    tipo = 'administrador' if tipo == 'admin' else tipo
    if tipo not in TODOS:
        raise ErroNegocio('Tipo de usuário inválido')
    if tipo == 'aluno':
        identificador = texto(dados, 'matricula', 30, obrigatorio=True, rotulo='Matrícula')
    else:
        identificador = texto(dados, 'email', 150, obrigatorio=True, rotulo='Email').lower()
    return tipo, identificador


@app.route('/api/recuperar-senha/canais', methods=['GET'])
def canais_recuperacao():
    return jsonify(envio.canais_disponiveis()), 200


@app.route('/api/recuperar-senha/solicitar', methods=['POST'])
def solicitar_recuperacao():
    """Envia um código de 6 dígitos. A resposta é a mesma exista ou não a conta."""
    dados = corpo_json()
    tipo, identificador = _identificacao_recuperacao(dados)
    canal = texto(dados, 'canal', 10).lower()
    if canal not in ('email', 'celular'):
        return erro('Escolha receber o código por email ou por celular')
    if not envio.canais_disponiveis()[canal]:
        return erro('O envio por ' + ('email' if canal == 'email' else 'SMS') +
                    ' ainda não foi configurado pela escola. Escolha a outra opção ou procure a secretaria.', 503)

    chave = f'recuperar|{request.remote_addr}|{identificador.lower()}'
    espera = db.segundos_bloqueio_login(chave)
    if espera:
        return erro(f'Muitos pedidos. Tente novamente em {espera // 60 + 1} minuto(s)', 429)
    db.registrar_falha_login(chave, config.RECUPERACAO_MAX_PEDIDOS, config.LOGIN_BLOQUEIO_MINUTOS)

    resposta = {'sucesso': True, 'mensagem': _RESPOSTA_RECUPERACAO[canal]}
    conta = db.conta_para_recuperacao(tipo, identificador)
    destino = conta and (conta['email'] if canal == 'email' else conta['celular'])
    if not conta or not destino or (canal == 'celular' and not envio.celular_e164(destino)):
        db.registrar_auditoria(tipo, conta and conta['id'], 'recuperar_senha_sem_destino', canal,
                               identificador[:60], '', request.remote_addr or '')
        return jsonify(resposta), 200

    codigo = f'{secrets.randbelow(10 ** 6):06d}'
    db.criar_codigo_recuperacao(conta['tipo'], conta['id'], canal,
                                _hash_codigo(conta['tipo'], conta['id'], codigo),
                                config.RECUPERACAO_CODIGO_MINUTOS)
    texto_msg = (f'Letras e Cores: seu código para criar uma nova senha é {codigo}. '
                 f'Ele vale por {config.RECUPERACAO_CODIGO_MINUTOS} minutos. '
                 'Se não foi você que pediu, ignore esta mensagem.')
    try:
        if canal == 'email':
            envio.enviar_email(destino, 'Código para redefinir sua senha - Letras e Cores',
                               f'Olá, {conta["nome"]}.\n\n{texto_msg}\n')
        else:
            envio.enviar_sms(destino, texto_msg)
    except envio.ErroEnvio as e:
        log.error('Recuperação de senha: %s', e)
        return erro('Não foi possível enviar o código agora. Tente a outra opção ou procure a secretaria.', 502)
    db.registrar_auditoria(conta['tipo'], conta['id'], 'recuperar_senha_codigo', canal, None, '',
                           request.remote_addr or '')
    return jsonify(resposta), 200


@app.route('/api/recuperar-senha/confirmar', methods=['POST'])
def confirmar_recuperacao():
    dados = corpo_json()
    tipo, identificador = _identificacao_recuperacao(dados)
    codigo = re.sub(r'\D', '', texto(dados, 'codigo', 20))
    nova = texto(dados, 'nova_senha', 128)
    mensagem = validar_senha(nova, config.SENHA_MIN_LENGTH_ALUNO if tipo == 'aluno' else config.SENHA_MIN_LENGTH)
    if mensagem:
        return erro(mensagem)

    chave = f'codigo|{request.remote_addr}|{identificador.lower()}'
    espera = db.segundos_bloqueio_login(chave)
    if espera:
        return erro(f'Muitas tentativas. Tente novamente em {espera // 60 + 1} minuto(s)', 429)

    conta = db.conta_para_recuperacao(tipo, identificador)
    if not conta or len(codigo) != 6 or not db.redefinir_senha_com_codigo(
            conta['tipo'], conta['id'], _hash_codigo(conta['tipo'], conta['id'], codigo), nova,
            config.RECUPERACAO_MAX_TENTATIVAS):
        db.registrar_falha_login(chave, config.LOGIN_MAX_FALHAS, config.LOGIN_BLOQUEIO_MINUTOS)
        return erro('Código inválido ou expirado. Peça um novo código.', 400)

    db.limpar_falhas_login(chave)
    db.limpar_falhas_login(f'{request.remote_addr}|{tipo}|{identificador.lower()}')
    db.registrar_auditoria(conta['tipo'], conta['id'], 'recuperar_senha_ok', '', None, '',
                           request.remote_addr or '')
    return jsonify({'sucesso': True, 'mensagem': 'Senha alterada. Entre com a nova senha.'}), 200


@app.route('/api/logout', methods=['POST'])
@jwt_required()
def logout():
    claims = get_jwt()
    db.revogar_token(claims['jti'], datetime.fromtimestamp(claims['exp'], timezone.utc).replace(tzinfo=None))
    return jsonify({'mensagem': 'Logout realizado com sucesso'}), 200


@app.route('/api/validar-token', methods=['GET'])
@requer_papel(*TODOS)
def validar_token():
    u = g.usuario
    return jsonify({'valido': True, 'user_id': u['id'], 'tipo': u['tipo'], 'nome': u['nome']}), 200


@app.route('/api/alterar-senha', methods=['POST'])
@requer_papel(*TODOS)
def alterar_senha():
    u = g.usuario
    dados = corpo_json()
    atual, nova = texto(dados, 'senha_atual', 128), texto(dados, 'nova_senha', 128)
    minimo = config.SENHA_MIN_LENGTH_ALUNO if u['tipo'] == 'aluno' else config.SENHA_MIN_LENGTH
    mensagem = validar_senha(nova, minimo)
    if mensagem:
        return erro(mensagem)
    if not db.verificar_senha_usuario(u['tipo'], u['id'], atual):
        return erro('Senha atual incorreta', 403)
    db.alterar_senha(u['tipo'], u['id'], nova)
    auditar('alterar_senha', u['tipo'], u['id'])
    return jsonify({'sucesso': True, 'mensagem': 'Senha alterada com sucesso'}), 200


@app.route('/api/validar-acesso-turma', methods=['POST'])
@requer_papel(*TODOS)
def validar_acesso_turma():
    u = g.usuario
    serie_id = inteiro(corpo_json().get('serie_id'), 'Série ID')
    if not pode_acessar_serie(u, serie_id):
        return erro('Acesso negado a esta turma', 403)
    return jsonify({'user_id': u['id'], 'user_type': u['tipo'], 'serie_id': serie_id,
                    'pode_acessar': True}), 200


# ===== USUÁRIOS ADMINISTRATIVOS E AUDITORIA (somente administrador) =====

def _dados_usuario(dados, criacao):
    nome = texto(dados, 'nome', 150, obrigatorio=criacao, rotulo='Nome')
    email = email_valido(texto(dados, 'email', 150).lower(), obrigatorio=criacao)
    senha = texto(dados, 'senha', 128)
    papel = texto(dados, 'papel', 30).lower() or None
    if papel and papel not in STAFF:
        raise ErroNegocio('Perfil inválido')
    if criacao and not papel:
        raise ErroNegocio('Perfil é obrigatório')
    if senha or criacao:
        mensagem = validar_senha(senha, config.SENHA_MIN_LENGTH)
        if mensagem:
            raise ErroNegocio(mensagem)
    return nome, email, senha, papel


def _celular(dados):
    """Celular opcional (usado na recuperação de senha por SMS). None = não veio no pedido."""
    if 'celular' not in dados:
        return None
    celular = texto(dados, 'celular', 30)
    if celular and not envio.celular_e164(celular):
        raise ErroNegocio('Celular inválido. Use DDD + número, ex.: (82) 99999-9999')
    return celular


@app.route('/api/usuarios', methods=['GET'])
@requer_papel(*ADMIN)
def listar_usuarios():
    return jsonify(db.listar_usuarios()), 200


@app.route('/api/usuarios', methods=['POST'])
@requer_papel(*ADMIN)
def criar_usuario():
    dados = corpo_json()
    nome, email, senha, papel = _dados_usuario(dados, criacao=True)
    novo_id = db.criar_usuario(nome, email, senha, papel, _celular(dados) or '')
    auditar('criar_usuario', 'usuarios', novo_id, papel)
    return jsonify({'sucesso': True, 'id': novo_id, 'mensagem': f'Usuário {nome} criado'}), 201


@app.route('/api/usuarios/<int:usuario_id>', methods=['PUT'])
@requer_papel(*ADMIN)
def editar_usuario(usuario_id):
    dados = corpo_json()
    nome, email, senha, papel = _dados_usuario(dados, criacao=False)
    ativo = dados.get('ativo')
    if usuario_id == g.usuario['id'] and (ativo is False or (papel and papel != 'administrador')):
        return erro('Você não pode desativar ou rebaixar a própria conta')
    if not db.atualizar_usuario(usuario_id, nome, email, senha, papel,
                                None if ativo is None else booleano(ativo), _celular(dados)):
        return erro('Usuário não encontrado ou nada para alterar', 404)
    auditar('editar_usuario', 'usuarios', usuario_id)
    return jsonify({'sucesso': True, 'mensagem': 'Usuário atualizado'}), 200


@app.route('/api/usuarios/<int:usuario_id>', methods=['DELETE'])
@requer_papel(*ADMIN)
def excluir_usuario(usuario_id):
    if usuario_id == g.usuario['id']:
        return erro('Você não pode excluir a própria conta')
    if not db.excluir_usuario(usuario_id):
        return erro('Usuário não encontrado', 404)
    auditar('excluir_usuario', 'usuarios', usuario_id)
    return jsonify({'sucesso': True, 'mensagem': 'Usuário excluído'}), 200


@app.route('/api/auditoria', methods=['GET'])
@requer_papel(*ADMIN)
def listar_auditoria():
    limite = min(request.args.get('limite', 200, type=int), 1000)
    return jsonify(db.listar_auditoria(limite)), 200


# ===== PROFESSORES =====

def _pode_ver_professor(usuario, professor_id):
    return usuario['tipo'] in STAFF or (usuario['tipo'] == 'professor' and usuario['id'] == professor_id)


@app.route('/api/professores', methods=['GET'])
@requer_papel(*STAFF)
def listar_professores():
    return jsonify(db.listar_professores()), 200


@app.route('/api/professores/<int:professor_id>', methods=['GET'])
@requer_papel(*STAFF, 'professor')
def obter_professor(professor_id):
    if not _pode_ver_professor(g.usuario, professor_id):
        return erro('Acesso negado', 403)
    professor = db.obter_professor_por_id(professor_id)
    return (jsonify(professor), 200) if professor else erro('Professor não encontrado', 404)


@app.route('/api/professores/<int:professor_id>/series', methods=['GET'])
@requer_papel(*STAFF, 'professor')
def obter_series_professor(professor_id):
    if not _pode_ver_professor(g.usuario, professor_id):
        return erro('Acesso negado', 403)
    return jsonify(db.obter_series_professor(professor_id)), 200


@app.route('/api/professores/<int:professor_id>/series/<int:serie_id>', methods=['POST'])
@requer_papel(*STAFF)
def adicionar_turma_professor(professor_id, serie_id):
    if not db.obter_professor_por_id(professor_id):
        return erro('Professor não encontrado', 404)
    if not db.obter_serie_por_id(serie_id):
        return erro('Série não encontrada', 404)
    db.adicionar_serie_professor(professor_id, serie_id)
    auditar('vincular_turma', 'professores', professor_id, f'serie {serie_id}')
    return jsonify({'sucesso': True, 'mensagem': 'Turma adicionada com sucesso'}), 200


@app.route('/api/professores/<int:professor_id>/series/<int:serie_id>', methods=['DELETE'])
@requer_papel(*STAFF)
def remover_turma_professor(professor_id, serie_id):
    db.remover_serie_professor(professor_id, serie_id)
    auditar('desvincular_turma', 'professores', professor_id, f'serie {serie_id}')
    return jsonify({'sucesso': True, 'mensagem': 'Turma removida com sucesso'}), 200


@app.route('/api/professores/<int:professor_id>/disciplinas-turma/<int:serie_id>', methods=['POST', 'DELETE'])
@requer_papel(*STAFF)
def vincular_disciplina_turma(professor_id, serie_id):
    disciplina_id = inteiro(corpo_json().get('disciplina_id'), 'Disciplina')
    if request.method == 'POST':
        if not db.professor_pode_acessar_turma(professor_id, serie_id):
            return erro('O professor não leciona nesta turma')
        db.adicionar_disciplina_professor_serie(professor_id, disciplina_id, serie_id)
    else:
        db.remover_disciplina_professor_serie(professor_id, disciplina_id, serie_id)
    auditar('vincular_disciplina_turma', 'professores', professor_id,
            f'{request.method} disciplina {disciplina_id} serie {serie_id}')
    return jsonify({'sucesso': True}), 200


@app.route('/api/professores', methods=['POST'])
@requer_papel(*GESTAO)
def criar_professor():
    dados = corpo_json()
    nome = texto(dados, 'nome', 150, True, 'Nome')
    email = email_valido(texto(dados, 'email', 150).lower())
    senha = texto(dados, 'senha', 128)
    mensagem = validar_senha(senha, config.SENHA_MIN_LENGTH)
    if mensagem:
        return erro(mensagem)
    cpf = cpf_formatado(texto(dados, 'cpf', 20))
    nascimento = data_iso(dados.get('data_nascimento'), 'Data de nascimento')
    novo_id = db.adicionar_professor(nome, email, senha, cpf, nascimento, texto(dados, 'celular', 30),
                                     texto(dados, 'endereco', 250), texto(dados, 'foto', 250),
                                     exibicao_site(dados.get('site_exibicao') or 'turma'))
    for disciplina_id in dados.get('disciplinas') or []:
        db.adicionar_disciplina_professor(novo_id, inteiro(disciplina_id, 'Disciplina'))
    for serie_id in dados.get('series') or []:
        db.adicionar_serie_professor(novo_id, inteiro(serie_id, 'Série'))
    auditar('criar_professor', 'professores', novo_id)
    return jsonify({'sucesso': True, 'id': novo_id, 'mensagem': f'Professor {nome} cadastrado com sucesso'}), 201


@app.route('/api/professores/<int:professor_id>', methods=['PUT'])
@requer_papel(*STAFF, 'professor')
def editar_professor(professor_id):
    u = g.usuario
    dados = corpo_json()
    if u['tipo'] == 'professor' and u['id'] != professor_id:
        return erro('Acesso negado', 403)
    if u['tipo'] in ('coordenador',):
        return erro('Acesso negado', 403)

    campos = dict(celular=texto(dados, 'celular', 30) if 'celular' in dados else None,
                  endereco=texto(dados, 'endereco', 250) if 'endereco' in dados else None,
                  foto=texto(dados, 'foto', 250) if 'foto' in dados else None)
    if u['tipo'] in GESTAO:
        if 'nome' in dados:
            campos['nome'] = texto(dados, 'nome', 150)
        if dados.get('email'):
            campos['email'] = email_valido(texto(dados, 'email', 150).lower())
        if 'cpf' in dados:
            campos['cpf'] = cpf_formatado(texto(dados, 'cpf', 20))
        if 'data_nascimento' in dados:
            campos['data_nascimento'] = data_iso(dados.get('data_nascimento'), 'Data de nascimento')
        if dados.get('site_exibicao'):
            campos['site_exibicao'] = exibicao_site(dados['site_exibicao'])
        senha = texto(dados, 'senha', 128)
        if senha:
            mensagem = validar_senha(senha, config.SENHA_MIN_LENGTH)
            if mensagem:
                return erro(mensagem)
            campos['senha'] = senha
    if not db.atualizar_professor(professor_id, **campos):
        return erro('Professor não encontrado ou nada para alterar', 404)
    auditar('editar_professor', 'professores', professor_id)
    return jsonify({'sucesso': True, 'mensagem': 'Professor atualizado com sucesso'}), 200


@app.route('/api/professores/<int:professor_id>', methods=['DELETE'])
@requer_papel(*GESTAO)
def deletar_professor(professor_id):
    motivo = texto(request.get_json(silent=True) or {}, 'motivo', 250) or 'Exclusão solicitada pela administração'
    if not db.excluir_professor(professor_id, motivo):
        return erro('Professor não encontrado', 404)
    auditar('excluir_professor', 'professores', professor_id, motivo)
    return jsonify({'sucesso': True, 'mensagem': 'Professor movido para o arquivo morto'}), 200


# ===== SITE PÚBLICO =====
# Rotas sem login usadas pelas páginas Equipe e Eventos. Só devolvem dados públicos
# (primeiro nome, turma, matéria, função e eventos); a escola gerencia tudo pelo painel.

def _hoje_maceio():
    # Maceió fica em UTC-3 o ano todo (sem horário de verão)
    return datetime.now(timezone(timedelta(hours=-3))).date().isoformat()


def _resposta_publica(dados):
    resposta = jsonify(dados)
    resposta.headers['Cache-Control'] = 'public, max-age=300'
    return resposta, 200


@app.route('/api/site/equipe', methods=['GET'])
def site_equipe():
    return _resposta_publica(db.equipe_publica())


@app.route('/api/site/eventos', methods=['GET'])
def site_eventos():
    eventos = [{k: e[k] for k in ('titulo', 'descricao', 'data', 'horario')}
               for e in db.listar_eventos(a_partir_de=_hoje_maceio())]
    return _resposta_publica(eventos)


def _dados_evento():
    dados = corpo_json()
    return dict(titulo=texto(dados, 'titulo', 120, True, 'Título'),
                data=data_iso(dados.get('data'), 'Data', obrigatorio=True),
                descricao=texto(dados, 'descricao', 600),
                horario=texto(dados, 'horario', 60))


@app.route('/api/eventos', methods=['GET'])
@requer_papel(*STAFF)
def listar_eventos():
    return jsonify(db.listar_eventos()), 200


@app.route('/api/eventos', methods=['POST'])
@requer_papel(*STAFF)
def criar_evento():
    novo_id = db.adicionar_evento(**_dados_evento())
    auditar('criar_evento', 'eventos', novo_id)
    return jsonify({'sucesso': True, 'id': novo_id, 'mensagem': 'Evento publicado no site'}), 201


@app.route('/api/eventos/<int:evento_id>', methods=['PUT'])
@requer_papel(*STAFF)
def editar_evento(evento_id):
    if not db.editar_evento(evento_id, **_dados_evento()):
        return erro('Evento não encontrado', 404)
    auditar('editar_evento', 'eventos', evento_id)
    return jsonify({'sucesso': True, 'mensagem': 'Evento atualizado'}), 200


@app.route('/api/eventos/<int:evento_id>', methods=['DELETE'])
@requer_papel(*STAFF)
def excluir_evento(evento_id):
    if not db.excluir_evento(evento_id):
        return erro('Evento não encontrado', 404)
    auditar('excluir_evento', 'eventos', evento_id)
    return jsonify({'sucesso': True, 'mensagem': 'Evento removido do site'}), 200


def _dados_apoio():
    dados = corpo_json()
    return (texto(dados, 'nome', 150, True, 'Nome'), texto(dados, 'funcao', 80, True, 'Função'))


@app.route('/api/equipe-apoio', methods=['GET'])
@requer_papel(*STAFF)
def listar_equipe_apoio():
    return jsonify(db.listar_equipe_apoio()), 200


@app.route('/api/equipe-apoio', methods=['POST'])
@requer_papel(*GESTAO)
def criar_equipe_apoio():
    novo_id = db.adicionar_equipe_apoio(*_dados_apoio())
    auditar('criar_equipe_apoio', 'equipe_apoio', novo_id)
    return jsonify({'sucesso': True, 'id': novo_id, 'mensagem': 'Pessoa adicionada à equipe de apoio'}), 201


@app.route('/api/equipe-apoio/<int:membro_id>', methods=['PUT'])
@requer_papel(*GESTAO)
def editar_equipe_apoio(membro_id):
    if not db.editar_equipe_apoio(membro_id, *_dados_apoio()):
        return erro('Registro não encontrado', 404)
    auditar('editar_equipe_apoio', 'equipe_apoio', membro_id)
    return jsonify({'sucesso': True, 'mensagem': 'Equipe de apoio atualizada'}), 200


@app.route('/api/equipe-apoio/<int:membro_id>', methods=['DELETE'])
@requer_papel(*GESTAO)
def excluir_equipe_apoio(membro_id):
    if not db.excluir_equipe_apoio(membro_id):
        return erro('Registro não encontrado', 404)
    auditar('excluir_equipe_apoio', 'equipe_apoio', membro_id)
    return jsonify({'sucesso': True, 'mensagem': 'Pessoa removida da equipe de apoio'}), 200


# ===== DISCIPLINAS E SÉRIES =====

@app.route('/api/disciplinas', methods=['GET'])
@requer_papel(*STAFF, 'professor')
def listar_disciplinas():
    return jsonify(db.listar_disciplinas()), 200


@app.route('/api/disciplinas', methods=['POST'])
@requer_papel(*STAFF)
def criar_disciplina():
    dados = corpo_json()
    nome = texto(dados, 'nome', 100, True, 'Nome da disciplina')
    novo_id = db.adicionar_disciplina(nome, texto(dados, 'descricao', 250))
    auditar('criar_disciplina', 'disciplinas', novo_id, nome)
    return jsonify({'sucesso': True, 'id': novo_id, 'mensagem': f'Disciplina {nome} cadastrada com sucesso'}), 201


@app.route('/api/disciplinas/<int:disciplina_id>', methods=['PUT'])
@requer_papel(*STAFF)
def editar_disciplina(disciplina_id):
    dados = corpo_json()
    nome = texto(dados, 'nome', 100) if 'nome' in dados else None
    if not db.editar_disciplina(disciplina_id, nome or None,
                                texto(dados, 'descricao', 250) if 'descricao' in dados else None):
        return erro('Disciplina não encontrada ou nada para alterar', 404)
    auditar('editar_disciplina', 'disciplinas', disciplina_id)
    return jsonify({'sucesso': True, 'mensagem': 'Disciplina atualizada com sucesso'}), 200


@app.route('/api/disciplinas/<int:disciplina_id>', methods=['DELETE'])
@requer_papel(*STAFF)
def deletar_disciplina(disciplina_id):
    if not db.excluir_disciplina(disciplina_id):
        return erro('Disciplina não encontrada', 404)
    auditar('excluir_disciplina', 'disciplinas', disciplina_id)
    return jsonify({'sucesso': True, 'mensagem': 'Disciplina deletada com sucesso'}), 200


@app.route('/api/series', methods=['GET'])
@requer_papel(*STAFF, 'professor')
def listar_series():
    return jsonify(db.listar_series(request.args.get('ano_letivo_id', type=int))), 200


def _dados_turma(dados, criacao):
    """Campos da turma (nível, turno, sala, vagas, ano letivo) presentes no corpo da requisição."""
    campos = {}
    if criacao or 'nome' in dados:
        campos['nome'] = texto(dados, 'nome', 100, criacao, 'Nome')
    if 'descricao' in dados:
        campos['descricao'] = texto(dados, 'descricao', 250)
    if dados.get('ano_letivo_id') not in (None, ''):
        campos['ano_letivo_id'] = inteiro(dados['ano_letivo_id'], 'Ano letivo')
    if dados.get('ano') not in (None, ''):
        campos['ano'] = inteiro(dados['ano'], 'Ano')
        if not 2000 <= campos['ano'] <= 2100:
            raise ErroNegocio('Ano letivo inválido')
    if 'nivel_id' in dados:
        campos['nivel_id'] = inteiro(dados['nivel_id'], 'Nível') if dados['nivel_id'] not in (None, '') else None
    if 'turno' in dados:
        campos['turno'] = texto(dados, 'turno', 20).lower()
    if 'sala' in dados:
        campos['sala'] = texto(dados, 'sala', 50)
    if 'vagas' in dados:
        campos['vagas'] = inteiro(dados['vagas'], 'Vagas') if dados['vagas'] not in (None, '') else None
    return campos


@app.route('/api/series', methods=['POST'])
@requer_papel(*STAFF)
def criar_serie():
    campos = _dados_turma(corpo_json(), criacao=True)
    novo_id = db.adicionar_serie(**campos)
    auditar('criar_serie', 'series', novo_id, campos['nome'])
    return jsonify({'sucesso': True, 'id': novo_id,
                    'mensagem': f"Turma {campos['nome']} cadastrada com sucesso"}), 201


@app.route('/api/series/<int:serie_id>', methods=['GET'])
@requer_papel(*STAFF, 'professor')
def obter_serie(serie_id):
    serie = db.obter_serie_por_id(serie_id)
    return (jsonify(serie), 200) if serie else erro('Série não encontrada', 404)


@app.route('/api/series/<int:serie_id>', methods=['PUT'])
@requer_papel(*STAFF)
def editar_serie(serie_id):
    if not db.editar_serie(serie_id, **_dados_turma(corpo_json(), criacao=False)):
        return erro('Série não encontrada ou nada para alterar', 404)
    auditar('editar_serie', 'series', serie_id)
    return jsonify({'sucesso': True, 'mensagem': 'Turma atualizada com sucesso'}), 200


@app.route('/api/series/<int:serie_id>', methods=['DELETE'])
@requer_papel(*STAFF)
def deletar_serie(serie_id):
    if not db.excluir_serie(serie_id):
        return erro('Série não encontrada', 404)
    auditar('excluir_serie', 'series', serie_id)
    return jsonify({'sucesso': True, 'mensagem': 'Série deletada com sucesso'}), 200


@app.route('/api/disciplinas-turma/<int:serie_id>', methods=['GET'])
@requer_papel(*STAFF, 'professor')
def listar_disciplinas_turma(serie_id):
    u = g.usuario
    if not pode_acessar_serie(u, serie_id):
        return erro('Acesso negado', 403)
    if u['tipo'] == 'professor':
        nomes = set(db.disciplinas_permitidas_professor(u['id'], serie_id))
        disciplinas = [d for d in db.listar_disciplinas() if d['nome'] in nomes]
    else:
        disciplinas = db.listar_disciplinas()
    return jsonify([{'id': d['id'], 'nome': d['nome']} for d in disciplinas]), 200


# ===== ALUNOS =====

def _dados_aluno(dados, criacao):
    campos = {}
    if criacao or 'nome' in dados:
        campos['nome'] = texto(dados, 'nome', 150, criacao, 'Nome')
    if 'email' in dados:
        campos['email'] = email_valido(texto(dados, 'email', 150).lower(), obrigatorio=False)
    if criacao or 'cpf' in dados:
        campos['cpf'] = cpf_formatado(texto(dados, 'cpf', 20), obrigatorio=criacao)
    if 'cpf_responsavel' in dados:
        campos['cpf_responsavel'] = cpf_formatado(texto(dados, 'cpf_responsavel', 20),
                                                  rotulo='CPF do responsável')
    for campo, maximo in (('endereco', 250), ('responsavel', 150), ('telefone', 30), ('naturalidade', 100)):
        if campo in dados:
            campos[campo] = texto(dados, campo, maximo)
    if 'data_nascimento' in dados:
        campos['data_nascimento'] = data_iso(dados.get('data_nascimento'), 'Data de nascimento')
    if criacao or dados.get('serie_id') not in (None, ''):
        campos['serie_id'] = inteiro(dados.get('serie_id'), 'Série')
    return campos


@app.route('/api/alunos', methods=['GET'])
@requer_papel(*STAFF, 'professor')
def listar_alunos():
    u = g.usuario
    serie_id = request.args.get('serie_id', type=int)
    # Alunos transferidos/egressos só aparecem quando pedidos (ex.: emissão de histórico)
    situacao = request.args.get('situacao', 'ativo')
    situacao = None if situacao == 'todos' else situacao
    if serie_id is not None:
        if not pode_acessar_serie(u, serie_id):
            return erro('Acesso negado a esta série', 403)
        return jsonify(db.listar_alunos(serie_id, situacao=situacao)), 200
    if u['tipo'] == 'professor':
        series = [s['id'] for s in db.obter_series_professor(u['id'], somente_abertas=True)]
        return jsonify(db.listar_alunos(series_ids=series, situacao='ativo')), 200
    return jsonify(db.listar_alunos(situacao=situacao)), 200


@app.route('/api/alunos/<int:aluno_id>', methods=['GET'])
@requer_papel(*STAFF, 'professor', 'aluno')
def obter_aluno(aluno_id):
    aluno = db.obter_aluno_por_id(aluno_id)
    if not aluno:
        return erro('Aluno não encontrado', 404)
    if not pode_acessar_aluno(g.usuario, aluno):
        return erro('Acesso negado', 403)
    return jsonify(aluno), 200


@app.route('/api/alunos', methods=['POST'])
@requer_papel(*GESTAO)
def criar_aluno():
    dados = corpo_json()
    campos = _dados_aluno(dados, criacao=True)
    senha = texto(dados, 'senha', 128)
    mensagem = validar_senha(senha, config.SENHA_MIN_LENGTH_ALUNO)
    if mensagem:
        return erro(mensagem)
    foto = salvar_foto(dados['foto']) if dados.get('foto') else None
    resultado = db.adicionar_aluno(
        campos['nome'], campos.get('email', ''), campos['cpf'], campos.get('cpf_responsavel', ''),
        campos.get('endereco', ''), senha, campos['serie_id'], campos.get('data_nascimento', ''),
        campos.get('responsavel', ''), campos.get('telefone', ''), foto,
        permitir_excedente=booleano(dados.get('permitir_excedente', False)),
        naturalidade=campos.get('naturalidade', ''))
    auditar('criar_aluno', 'alunos', resultado['id'], resultado['matricula'])
    return jsonify({'sucesso': True, 'id': resultado['id'], 'matricula': resultado['matricula'],
                    'mensagem': f"Aluno {campos['nome']} cadastrado com sucesso. Matrícula: {resultado['matricula']}"}), 201


@app.route('/api/alunos/<int:aluno_id>', methods=['PUT'])
@requer_papel(*GESTAO)
def editar_aluno(aluno_id):
    dados = corpo_json()
    campos = _dados_aluno(dados, criacao=False)
    senha = texto(dados, 'senha', 128)
    if senha:
        mensagem = validar_senha(senha, config.SENHA_MIN_LENGTH_ALUNO)
        if mensagem:
            return erro(mensagem)
        campos['senha'] = senha
    if dados.get('foto'):
        campos['foto'] = salvar_foto(dados['foto'])
    if not db.atualizar_aluno(aluno_id, permitir_excedente=booleano(dados.get('permitir_excedente', False)),
                              **campos):
        return erro('Aluno não encontrado ou nada para alterar', 404)
    auditar('editar_aluno', 'alunos', aluno_id)
    return jsonify({'sucesso': True, 'mensagem': 'Aluno atualizado com sucesso'}), 200


@app.route('/api/alunos/<int:aluno_id>', methods=['DELETE'])
@requer_papel(*GESTAO)
def deletar_aluno(aluno_id):
    motivo = texto(request.get_json(silent=True) or {}, 'motivo', 250) or 'Exclusão solicitada pela administração'
    if not db.excluir_aluno(aluno_id, motivo):
        return erro('Aluno não encontrado', 404)
    auditar('excluir_aluno', 'alunos', aluno_id, motivo)
    return jsonify({'sucesso': True, 'mensagem': 'Aluno movido para o arquivo morto'}), 200


# ===== ARQUIVO MORTO =====

@app.route('/api/arquivo-morto', methods=['GET'])
@requer_papel(*GESTAO)
def listar_arquivo_morto():
    return jsonify(db.listar_arquivo_morto()), 200


@app.route('/api/arquivo-morto/restaurar/<string:entidade>/<int:registro_id>', methods=['POST'])
@requer_papel(*GESTAO)
def restaurar_arquivo_morto(entidade, registro_id):
    if entidade not in ('professor', 'aluno'):
        return erro('Tipo inválido')
    restaurar = db.restaurar_professor if entidade == 'professor' else db.restaurar_aluno
    if not restaurar(registro_id):
        return erro('Registro não encontrado no arquivo morto', 404)
    auditar(f'restaurar_{entidade}', f'{entidade}s', registro_id)
    return jsonify({'sucesso': True, 'mensagem': f'{entidade.capitalize()} restaurado com sucesso'}), 200


# ===== FREQUÊNCIA =====

@app.route('/api/frequencia', methods=['GET'])
@requer_papel(*STAFF, 'professor')
def listar_frequencia():
    u = g.usuario
    serie_id = request.args.get('serie_id', type=int)
    if u['tipo'] == 'professor':
        if serie_id is None:
            return erro('Informe a série (serie_id)')
        if not pode_acessar_serie(u, serie_id):
            return erro('Acesso negado', 403)
    return jsonify(db.listar_frequencia(serie_id)), 200


@app.route('/api/frequencia/<int:aluno_id>', methods=['GET'])
@requer_papel(*STAFF, 'professor', 'aluno')
def frequencia_do_aluno(aluno_id):
    aluno = aluno_ou_404(aluno_id)
    if not pode_acessar_aluno(g.usuario, aluno):
        return erro('Acesso negado', 403)
    ano = ano_do_filtro(aluno)
    if ano:
        return jsonify(db.obter_frequencia_aluno(aluno_id, *db.intervalo_ano_letivo(ano))), 200
    return jsonify(db.obter_frequencia_aluno(aluno_id)), 200


@app.route('/api/frequencia', methods=['POST'])
@requer_papel(*PEDAGOGICO, 'professor')
def registrar_frequencia():
    dados = corpo_json()
    aluno = aluno_ou_404(inteiro(dados.get('aluno_id'), 'Aluno'))
    if not pode_acessar_serie(g.usuario, aluno['serie_id']):
        return erro('Acesso negado a esta turma', 403)
    data = data_iso(dados.get('data'), 'Data', obrigatorio=True)
    bloqueio = bloqueio_lancamento(aluno['serie_id'], data=data)
    if bloqueio:
        return bloqueio
    freq_id = db.registrar_frequencia(aluno['id'], data, booleano(dados.get('presente', True)),
                                      texto(dados, 'observacao', 200))
    auditar('registrar_frequencia', 'alunos', aluno['id'], data)
    return jsonify({'sucesso': True, 'id': freq_id, 'mensagem': 'Frequência registrada com sucesso'}), 201


# ===== NOTAS =====

@app.route('/api/notas', methods=['GET'])
@requer_papel(*STAFF, 'professor')
def listar_notas():
    u = g.usuario
    serie_id = request.args.get('serie_id', type=int)
    disciplinas = None
    if u['tipo'] == 'professor':
        if serie_id is None:
            return erro('Informe a série (serie_id)')
        if not pode_acessar_serie(u, serie_id):
            return erro('Acesso negado', 403)
        disciplinas = db.disciplinas_permitidas_professor(u['id'], serie_id)
    return jsonify(db.listar_notas(serie_id, disciplinas)), 200


@app.route('/api/notas/<int:aluno_id>', methods=['GET'])
@requer_papel(*STAFF, 'professor', 'aluno')
def notas_do_aluno(aluno_id):
    u = g.usuario
    aluno = aluno_ou_404(aluno_id)
    if not pode_acessar_aluno(u, aluno):
        return erro('Acesso negado', 403)
    ano = ano_do_filtro(aluno)
    notas = db.obter_notas_aluno(aluno_id, ano_letivo_id=ano['id'] if ano else None)
    if u['tipo'] == 'professor':
        permitidas = {d.casefold() for d in db.disciplinas_permitidas_professor(u['id'], aluno['serie_id'])}
        notas = [n for n in notas if n['disciplina'].casefold() in permitidas]
    return jsonify(notas), 200


@app.route('/api/notas', methods=['POST'])
@requer_papel(*PEDAGOGICO, 'professor')
def registrar_nota():
    u = g.usuario
    dados = corpo_json()
    aluno = aluno_ou_404(inteiro(dados.get('aluno_id'), 'Aluno'))
    disciplina = texto(dados, 'disciplina', 100, True, 'Disciplina')
    bimestre = inteiro(dados.get('bimestre'), 'Bimestre')
    if bimestre not in config.BIMESTRES:
        return erro('Bimestre inválido')
    avm, avb, rec = (nota_valida(dados.get(c), c.upper()) for c in ('avm', 'avb', 'rec'))
    nota = nota_valida(dados.get('nota'), 'Nota')
    if avm is None and avb is None and rec is None and nota is None:
        return erro('Informe AVM, AVB, REC ou nota')
    if u['tipo'] == 'professor':
        if not pode_acessar_serie(u, aluno['serie_id']):
            return erro('Acesso negado a esta turma', 403)
        permitidas = {d.casefold() for d in db.disciplinas_permitidas_professor(u['id'], aluno['serie_id'])}
        if disciplina.casefold() not in permitidas:
            return erro('Você não leciona esta disciplina nesta turma', 403)
        professor_id = u['id']
    elif dados.get('professor_id') not in (None, ''):
        professor_id = inteiro(dados.get('professor_id'), 'Professor')
        if not db.obter_professor_por_id(professor_id):
            return erro('Professor não encontrado', 404)
    else:
        # Coordenação corrigindo/lançando: mantém quem lançou a nota ou o professor da disciplina na turma
        turma = db.obter_serie_por_id(aluno['serie_id'])
        professor_id = db.inferir_professor_nota(aluno['id'], aluno['serie_id'], disciplina, bimestre,
                                                 turma['ano_letivo_id'] if turma else None)
        if not professor_id:
            return erro('Não há professor vinculado a esta disciplina na turma. Informe o professor (professor_id).')

    bloqueio = bloqueio_lancamento(aluno['serie_id'], bimestre=bimestre)
    if bloqueio:
        return bloqueio

    nota_id = db.registrar_nota(aluno['id'], professor_id, disciplina, nota, bimestre,
                                texto(dados, 'observacao', 250), avm, avb, rec)
    auditar('registrar_nota', 'alunos', aluno['id'], f'{disciplina} B{bimestre}')
    return jsonify({'sucesso': True, 'id': nota_id, 'mensagem': 'Nota registrada com sucesso'}), 201


# ===== ESTATÍSTICAS =====

@app.route('/api/estatisticas', methods=['GET'])
@requer_papel(*STAFF)
def obter_estatisticas():
    return jsonify(db.obter_estatisticas()), 200


# ===== DASHBOARD DO ALUNO =====

@app.route('/api/aluno/atividades', methods=['GET'])
@requer_papel('aluno')
def obter_atividades_aluno():
    aluno = aluno_ou_404(g.usuario['id'])
    return jsonify(db.obter_atividades_turma(aluno['serie_id'])), 200


@app.route('/api/aluno/frequencia', methods=['GET'])
@requer_papel('aluno')
def obter_frequencia_aluno():
    aluno = aluno_ou_404(g.usuario['id'])
    ano = ano_do_filtro(aluno)
    registros = (db.obter_frequencia_aluno(aluno['id'], *db.intervalo_ano_letivo(ano)) if ano
                 else db.obter_frequencia_aluno(aluno['id']))
    por_mes = {}
    for registro in registros:
        observacao = registro.get('observacao') or ''
        if 'SEM_AULA' in observacao or 'FERIADO' in observacao or not eh_dia_util(registro['data']):
            continue
        mes = por_mes.setdefault(registro['data'][:7], {'mes': registro['data'][:7], 'dias_uteis': 0,
                                                        'faltas': 0, 'presencas': 0, 'percentual': 0})
        mes['dias_uteis'] += 1
        mes['presencas' if registro['presente'] else 'faltas'] += 1

    resultado, total_dias, total_faltas = [], 0, 0
    for chave in sorted(por_mes):
        mes = por_mes[chave]
        mes['percentual'] = round(mes['presencas'] / mes['dias_uteis'] * 100, 1)
        total_dias += mes['dias_uteis']
        total_faltas += mes['faltas']
        resultado.append(mes)
    percentual = round((total_dias - total_faltas) / total_dias * 100, 1) if total_dias else 0
    return jsonify({'resumo': {'dias_uteis_totais': total_dias, 'faltas_totais': total_faltas,
                               'percentual_geral': percentual}, 'por_mes': resultado}), 200


@app.route('/api/aluno/notas', methods=['GET'])
@requer_papel('aluno')
def obter_notas_aluno():
    aluno = aluno_ou_404(g.usuario['id'])
    ano = ano_do_filtro(aluno)
    return jsonify([{
        'id': n['id'], 'disciplina': n['disciplina'], 'bimestre': n['bimestre'], 'avm': n['avm'],
        'avb': n['avb'], 'rec': n['rec'], 'mb': n['mb'], 'observacao': n['observacao'],
        'professor_nome': n['professor_nome'] or 'Não definido',
    } for n in db.obter_notas_aluno(aluno['id'], ano_letivo_id=ano['id'] if ano else None)]), 200


# ===== ATIVIDADES =====

@app.route('/api/atividades', methods=['GET'])
@requer_papel(*STAFF, 'professor', 'aluno')
def obter_atividades():
    u = g.usuario
    if u['tipo'] == 'aluno':
        serie_id = aluno_ou_404(u['id'])['serie_id']
    else:
        serie_id = request.args.get('serie_id', type=int)
        if serie_id is None:
            return erro('Informe a série (serie_id)')
        if not pode_acessar_serie(u, serie_id):
            return erro('Acesso negado', 403)
    return jsonify([{
        'id': a['id'], 'serie_id': a['serie_id'], 'titulo': a['titulo'], 'descricao': a['descricao'],
        'data_criacao': a['data_criacao'], 'data_entrega': a['data_entrega'],
        'hora_inicio': a['hora_inicio'], 'hora_fim': a['hora_fim'], 'tipo': a['tipo'],
        'professor_id': a['professor_id'], 'professor': a['professor_nome'] or 'Não definido',
    } for a in db.obter_atividades_turma(serie_id)]), 200


def _pode_alterar_atividade(usuario, atividade):
    if usuario['tipo'] in PEDAGOGICO:
        return True
    return usuario['tipo'] == 'professor' and atividade['professor_id'] == usuario['id']


def _horario(dados, campo, rotulo):
    valor = texto(dados, campo, 5)
    if valor and not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', valor):
        raise ErroNegocio(f'{rotulo} inválida (use HH:MM)')
    return valor


def _data_da_atividade(data_entrega, data_criacao):
    """A data que define o bimestre da atividade: a do evento; sem ela, a de criação (ou hoje)."""
    return data_entrega or data_criacao or datetime.now().strftime('%Y-%m-%d')


@app.route('/api/atividades', methods=['POST'])
@requer_papel(*PEDAGOGICO, 'professor')
def criar_atividade():
    u = g.usuario
    dados = corpo_json()
    serie_id = inteiro(dados.get('serie_id'), 'Série')
    titulo = texto(dados, 'titulo', 150, True, 'Título')
    if not db.obter_serie_por_id(serie_id):
        return erro('Série não encontrada', 404)
    if u['tipo'] == 'professor':
        if not pode_acessar_serie(u, serie_id):
            return erro('Acesso negado a esta turma', 403)
        professor_id = u['id']
    else:
        professor_id = inteiro(dados.get('professor_id'), 'Professor')
        if not db.obter_professor_por_id(professor_id):
            return erro('Professor não encontrado', 404)
    data_criacao = data_iso(dados.get('data_criacao'), 'Data de criação')
    data_entrega = data_iso(dados.get('data_entrega'), 'Data de entrega')
    hora_inicio, hora_fim = _horario(dados, 'hora_inicio', 'Hora de início'), _horario(dados, 'hora_fim', 'Hora de fim')
    bloqueio = bloqueio_lancamento(serie_id, data=_data_da_atividade(data_entrega, data_criacao))
    if bloqueio:
        return bloqueio
    atividade_id = db.criar_atividade(
        serie_id, professor_id, titulo, texto(dados, 'descricao', 2000), data_criacao, data_entrega,
        hora_inicio, hora_fim, texto(dados, 'tipo', 30))
    auditar('criar_atividade', 'atividades', atividade_id)
    return jsonify({'sucesso': True, 'id': atividade_id, 'mensagem': 'Atividade criada com sucesso'}), 201


@app.route('/api/atividades/<int:atividade_id>', methods=['PUT'])
@requer_papel(*PEDAGOGICO, 'professor')
def atualizar_atividade(atividade_id):
    atividade = db.obter_atividade_por_id(atividade_id)
    if not atividade:
        return erro('Atividade não encontrada', 404)
    if not _pode_alterar_atividade(g.usuario, atividade):
        return erro('Acesso negado', 403)
    dados = corpo_json()
    status = texto(dados, 'status', 20) if 'status' in dados else None
    if status is not None and status not in ('ativa', 'concluida', 'cancelada'):
        return erro('Status inválido')
    nova_criacao = data_iso(dados.get('data_criacao'), 'Data de criação') if 'data_criacao' in dados else None
    nova_entrega = data_iso(dados.get('data_entrega'), 'Data de entrega') if 'data_entrega' in dados else None
    # Vale o prazo do bimestre da data atual da atividade e também o da nova data (se ela mudar)
    for data in {_data_da_atividade(atividade['data_entrega'], atividade['data_criacao']),
                 _data_da_atividade(nova_entrega or atividade['data_entrega'], nova_criacao or atividade['data_criacao'])}:
        bloqueio = bloqueio_lancamento(atividade['serie_id'], data=data)
        if bloqueio:
            return bloqueio
    db.atualizar_atividade(
        atividade_id,
        titulo=texto(dados, 'titulo', 150) or None if 'titulo' in dados else None,
        descricao=texto(dados, 'descricao', 2000) if 'descricao' in dados else None,
        data_criacao=nova_criacao or None, data_entrega=nova_entrega or None, status=status,
        hora_inicio=_horario(dados, 'hora_inicio', 'Hora de início') if 'hora_inicio' in dados else None,
        hora_fim=_horario(dados, 'hora_fim', 'Hora de fim') if 'hora_fim' in dados else None,
        tipo=texto(dados, 'tipo', 30) if 'tipo' in dados else None)
    auditar('editar_atividade', 'atividades', atividade_id)
    return jsonify({'sucesso': True, 'mensagem': 'Atividade atualizada com sucesso'}), 200


@app.route('/api/atividades/<int:atividade_id>', methods=['DELETE'])
@requer_papel(*PEDAGOGICO, 'professor')
def deletar_atividade(atividade_id):
    atividade = db.obter_atividade_por_id(atividade_id)
    if not atividade:
        return erro('Atividade não encontrada', 404)
    if not _pode_alterar_atividade(g.usuario, atividade):
        return erro('Acesso negado', 403)
    bloqueio = bloqueio_lancamento(atividade['serie_id'],
                                   data=_data_da_atividade(atividade['data_entrega'], atividade['data_criacao']))
    if bloqueio:
        return bloqueio
    db.excluir_atividade(atividade_id)
    auditar('excluir_atividade', 'atividades', atividade_id)
    return jsonify({'sucesso': True, 'mensagem': 'Atividade excluída com sucesso'}), 200


# ===== PRAZOS DE LANÇAMENTO E REABERTURA =====

@app.route('/api/series/<int:serie_id>/professores', methods=['GET'])
@requer_papel(*STAFF, 'professor')
def professores_da_turma(serie_id):
    if not pode_acessar_serie(g.usuario, serie_id):
        return erro('Acesso negado', 403)
    return jsonify(db.professores_da_turma(serie_id)), 200


@app.route('/api/prazos', methods=['GET'])
@requer_papel(*STAFF, 'professor')
def situacao_dos_prazos():
    """Situação de cada bimestre para a turma (e para o professor logado): usada nos avisos do diário e da agenda."""
    serie_id = request.args.get('serie_id', type=int)
    if serie_id is None:
        return erro('Informe a turma (serie_id)')
    if not pode_acessar_serie(g.usuario, serie_id):
        return erro('Acesso negado', 403)
    professor_id = g.usuario['id'] if g.usuario['tipo'] == 'professor' else None
    return jsonify({'sem_limite': g.usuario['tipo'] != 'professor',
                    'prazos': db.situacao_prazos(serie_id, professor_id)}), 200


@app.route('/api/anos-letivos/<int:ano_id>/prazos', methods=['GET'])
@requer_papel(*PEDAGOGICO)
def listar_prazos(ano_id):
    if not db.obter_ano_letivo(ano_id):
        return erro('Ano letivo não encontrado', 404)
    return jsonify(db.listar_prazos(ano_id)), 200


@app.route('/api/anos-letivos/<int:ano_id>/prazos', methods=['PUT'])
@requer_papel(*PEDAGOGICO)
def salvar_prazos(ano_id):
    itens = corpo_json().get('prazos')
    if not isinstance(itens, list) or not itens:
        return erro('Informe a lista de prazos')
    limpos = []
    for item in itens:
        if not isinstance(item, dict):
            return erro('Prazo inválido')
        limpos.append({
            'bimestre': inteiro(item.get('bimestre'), 'Bimestre'),
            'periodo_inicio': data_iso(item.get('periodo_inicio'), 'Início do bimestre') or None,
            'periodo_fim': data_iso(item.get('periodo_fim'), 'Fim do bimestre') or None,
            'lancamento_inicio': data_iso(item.get('lancamento_inicio'), 'Abertura do lançamento') or None,
            'lancamento_fim': data_iso(item.get('lancamento_fim'), 'Fechamento do lançamento') or None})
    db.salvar_prazos(ano_id, limpos)
    auditar('salvar_prazos', 'anos_letivos', ano_id)
    return jsonify({'sucesso': True, 'mensagem': 'Prazos de lançamento salvos'}), 200


@app.route('/api/anos-letivos/<int:ano_id>/prazos/gerar', methods=['POST'])
@requer_papel(*PEDAGOGICO)
def gerar_prazos(ano_id):
    dados = request.get_json(silent=True) or {}
    extra = numero(dados.get('dias_extra', 7), 'Dias extras', 0, 90, True)
    itens = db.gerar_prazos_padrao(ano_id, extra, booleano(dados.get('substituir', False)))
    auditar('gerar_prazos', 'anos_letivos', ano_id)
    return jsonify({'sucesso': True, 'prazos': itens, 'mensagem': 'Prazos gerados a partir das datas do ano letivo'}), 201


@app.route('/api/anos-letivos/<int:ano_id>/reaberturas', methods=['POST'])
@requer_papel(*PEDAGOGICO)
def reabrir_prazo(ano_id):
    dados = corpo_json()
    bimestre = inteiro(dados.get('bimestre'), 'Bimestre')
    reabertura_id = db.criar_reabertura(
        ano_id, bimestre, data_iso(dados.get('ate'), 'Data limite', obrigatorio=True),
        texto(dados, 'motivo', 300, True, 'Motivo'),
        inteiro(dados['professor_id'], 'Professor') if dados.get('professor_id') not in (None, '') else None,
        inteiro(dados['serie_id'], 'Turma') if dados.get('serie_id') not in (None, '') else None,
        f"{g.usuario['tipo']}:{g.usuario['nome']}")
    auditar('reabrir_prazo', 'anos_letivos', ano_id,
            f"{bimestre}º bim até {dados.get('ate')} (prof {dados.get('professor_id') or 'todos'}): {dados.get('motivo')}")
    return jsonify({'sucesso': True, 'id': reabertura_id, 'mensagem': 'Prazo reaberto'}), 201


@app.route('/api/reaberturas/<int:reabertura_id>', methods=['DELETE'])
@requer_papel(*PEDAGOGICO)
def revogar_reabertura(reabertura_id):
    if not db.revogar_reabertura(reabertura_id):
        return erro('Reabertura não encontrada', 404)
    auditar('revogar_reabertura', 'reaberturas_prazo', reabertura_id)
    return jsonify({'sucesso': True, 'mensagem': 'Reabertura encerrada'}), 200


# ===== ANOS LETIVOS, NÍVEIS E GRADE CURRICULAR =====

@app.route('/api/anos-letivos', methods=['GET'])
@requer_papel(*STAFF)
def listar_anos_letivos():
    return jsonify(db.listar_anos_letivos()), 200


@app.route('/api/anos-letivos', methods=['POST'])
@requer_papel(*GESTAO)
def criar_ano_letivo():
    dados = corpo_json()
    ano = inteiro(dados.get('ano'), 'Ano')
    if not 2000 <= ano <= 2100:
        return erro('Ano letivo inválido')
    novo_id = db.criar_ano_letivo(ano, data_iso(dados.get('data_inicio'), 'Data de início'),
                                  data_iso(dados.get('data_fim'), 'Data de fim'))
    auditar('criar_ano_letivo', 'anos_letivos', novo_id, str(ano))
    return jsonify({'sucesso': True, 'id': novo_id, 'mensagem': f'Ano letivo {ano} criado'}), 201


@app.route('/api/anos-letivos/<int:ano_id>', methods=['PUT'])
@requer_papel(*GESTAO)
def editar_ano_letivo(ano_id):
    dados = corpo_json()
    inicio = data_iso(dados.get('data_inicio'), 'Data de início') if 'data_inicio' in dados else None
    fim = data_iso(dados.get('data_fim'), 'Data de fim') if 'data_fim' in dados else None
    if not db.atualizar_ano_letivo(ano_id, inicio, fim):
        return erro('Ano letivo não encontrado', 404)
    auditar('editar_ano_letivo', 'anos_letivos', ano_id)
    return jsonify({'sucesso': True, 'mensagem': 'Ano letivo atualizado'}), 200


@app.route('/api/anos-letivos/<int:ano_id>/ativar', methods=['POST'])
@requer_papel(*GESTAO)
def ativar_ano_letivo(ano_id):
    if not db.ativar_ano_letivo(ano_id):
        return erro('Ano letivo não encontrado', 404)
    auditar('ativar_ano_letivo', 'anos_letivos', ano_id)
    return jsonify({'sucesso': True, 'mensagem': 'Ano letivo ativado'}), 200


@app.route('/api/anos-letivos/<int:ano_id>/encerrar', methods=['POST'])
@requer_papel(*PEDAGOGICO)
def encerrar_ano_letivo(ano_id):
    forcar = booleano((request.get_json(silent=True) or {}).get('forcar', False))
    resumo = db.encerrar_ano_letivo(ano_id, forcar)
    auditar('encerrar_ano_letivo', 'anos_letivos', ano_id, str(resumo))
    return jsonify({'sucesso': True, 'resumo': resumo, 'mensagem': 'Ano letivo encerrado'}), 200


@app.route('/api/anos-letivos/<int:ano_id>/copiar-turmas', methods=['POST'])
@requer_papel(*GESTAO)
def copiar_turmas_ano_letivo(ano_id):
    dados = corpo_json()
    resumo = db.copiar_turmas(ano_id, inteiro(dados.get('ano_letivo_origem_id'), 'Ano de origem'),
                              booleano(dados.get('copiar_professores', True)))
    auditar('copiar_turmas', 'anos_letivos', ano_id, str(resumo))
    return jsonify({'sucesso': True, **resumo,
                    'mensagem': f"{resumo['criadas']} turma(s) criada(s), {resumo['ignoradas']} já existiam"}), 200


@app.route('/api/anos-letivos/<int:ano_id>/resultados', methods=['GET'])
@requer_papel(*STAFF)
def resultados_ano_letivo(ano_id):
    if not db.obter_ano_letivo(ano_id):
        return erro('Ano letivo não encontrado', 404)
    return jsonify(db.listar_resultados_ano(ano_id)), 200


@app.route('/api/niveis', methods=['GET'])
@requer_papel(*STAFF, 'professor')
def listar_niveis():
    return jsonify(db.listar_niveis()), 200


@app.route('/api/niveis', methods=['POST'])
@requer_papel(*GESTAO)
def criar_nivel():
    dados = corpo_json()
    novo_id = db.criar_nivel(texto(dados, 'nome', 100, True, 'Nome'), inteiro(dados.get('ordem'), 'Ordem'),
                             booleano(dados.get('promocao_automatica', False)))
    auditar('criar_nivel', 'niveis', novo_id)
    return jsonify({'sucesso': True, 'id': novo_id, 'mensagem': 'Nível cadastrado'}), 201


@app.route('/api/niveis/<int:nivel_id>', methods=['PUT'])
@requer_papel(*GESTAO)
def editar_nivel(nivel_id):
    dados = corpo_json()
    if not db.atualizar_nivel(
            nivel_id, texto(dados, 'nome', 100) or None if 'nome' in dados else None,
            inteiro(dados['ordem'], 'Ordem') if dados.get('ordem') not in (None, '') else None,
            booleano(dados['ativo']) if 'ativo' in dados else None,
            booleano(dados['promocao_automatica']) if 'promocao_automatica' in dados else None):
        return erro('Nível não encontrado ou nada para alterar', 404)
    auditar('editar_nivel', 'niveis', nivel_id)
    return jsonify({'sucesso': True, 'mensagem': 'Nível atualizado'}), 200


@app.route('/api/niveis/<int:nivel_id>/grade', methods=['GET'])
@requer_papel(*STAFF)
def obter_grade(nivel_id):
    return jsonify(db.obter_grade(nivel_id)), 200


@app.route('/api/niveis/<int:nivel_id>/grade', methods=['PUT'])
@requer_papel(*STAFF)
def definir_grade(nivel_id):
    itens = corpo_json().get('disciplinas')
    if not isinstance(itens, list):
        return erro('Informe a lista de disciplinas')
    limpos = []
    for item in itens:
        if not isinstance(item, dict):
            return erro('Disciplina inválida')
        carga = inteiro(item['carga_horaria'], 'Carga horária') if item.get('carga_horaria') not in (None, '') else None
        limpos.append({'disciplina_id': inteiro(item.get('disciplina_id'), 'Disciplina'), 'carga_horaria': carga})
    total = db.definir_grade(nivel_id, limpos)
    auditar('definir_grade', 'niveis', nivel_id, f'{total} disciplinas')
    return jsonify({'sucesso': True, 'mensagem': f'Grade curricular salva ({total} disciplinas)'}), 200


# ===== MATRÍCULAS E REMATRÍCULA =====

@app.route('/api/alunos/<int:aluno_id>/matriculas', methods=['GET'])
@requer_papel(*STAFF, 'aluno')
def matriculas_do_aluno(aluno_id):
    aluno = aluno_ou_404(aluno_id)
    if not pode_acessar_aluno(g.usuario, aluno):
        return erro('Acesso negado', 403)
    return jsonify(db.listar_matriculas_aluno(aluno_id)), 200


@app.route('/api/matriculas/<int:matricula_id>/resultado', methods=['PUT'])
@requer_papel(*PEDAGOGICO)
def definir_resultado_matricula(matricula_id):
    dados = corpo_json()
    calculo = db.definir_resultado_manual(matricula_id, texto(dados, 'resultado', 20).lower(),
                                          texto(dados, 'motivo', 500))
    auditar('resultado_manual', 'matriculas', matricula_id, f"{calculo['resultado']}: {dados.get('motivo')}")
    return jsonify({'sucesso': True, 'resultado': calculo['resultado'],
                    'mensagem': 'Resultado final registrado'}), 200


@app.route('/api/matriculas/<int:matricula_id>/situacao', methods=['POST'])
@requer_papel(*GESTAO)
def situacao_matricula(matricula_id):
    dados = corpo_json()
    situacao = texto(dados, 'situacao', 20).lower()
    if not db.registrar_situacao_matricula(matricula_id, situacao, texto(dados, 'motivo', 250)):
        return erro('Matrícula não encontrada', 404)
    auditar('situacao_matricula', 'matriculas', matricula_id, situacao)
    return jsonify({'sucesso': True, 'mensagem': f'Matrícula marcada como {situacao}'}), 200


@app.route('/api/rematriculas/previa', methods=['GET'])
@requer_papel(*STAFF)
def previa_rematricula():
    ano_id = request.args.get('ano_letivo_id', type=int)
    if ano_id is None:
        return erro('Informe o ano letivo de destino (ano_letivo_id)')
    return jsonify(db.previa_rematricula(ano_id)), 200


@app.route('/api/rematriculas', methods=['POST'])
@requer_papel(*GESTAO)
def confirmar_rematricula():
    dados = corpo_json()
    resultado = db.rematricular(
        inteiro(dados.get('aluno_id'), 'Aluno'), inteiro(dados.get('ano_letivo_id'), 'Ano letivo'),
        inteiro(dados['serie_id'], 'Turma') if dados.get('serie_id') not in (None, '') else None,
        booleano(dados.get('permitir_excedente', False)))
    auditar('rematricula', 'alunos', resultado['aluno_id'], str(resultado))
    return jsonify({'sucesso': True, **resultado}), 201


@app.route('/api/rematriculas/lote', methods=['POST'])
@requer_papel(*GESTAO)
def confirmar_rematricula_em_lote():
    dados = corpo_json()
    ids = dados.get('aluno_ids')
    if ids is not None:
        if not isinstance(ids, list):
            return erro('aluno_ids deve ser uma lista')
        ids = [inteiro(i, 'Aluno') for i in ids]
    resultados = db.rematricular_lote(inteiro(dados.get('ano_letivo_id'), 'Ano letivo'), ids,
                                      booleano(dados.get('permitir_excedente', False)))
    ok = sum(1 for r in resultados if r['ok'])
    auditar('rematricula_lote', 'anos_letivos', dados.get('ano_letivo_id'), f'{ok}/{len(resultados)}')
    return jsonify({'sucesso': True, 'confirmadas': ok, 'falhas': len(resultados) - ok,
                    'resultados': resultados}), 200


# ===== RESPONSÁVEIS =====

def _dados_responsavel(dados, criacao):
    campos = {}
    if criacao or 'nome' in dados:
        campos['nome'] = texto(dados, 'nome', 150, criacao, 'Nome do responsável')
    if 'cpf' in dados:
        campos['cpf'] = cpf_formatado(texto(dados, 'cpf', 20), rotulo='CPF do responsável')
    for campo, maximo in (('telefone', 30), ('telefone2', 30), ('endereco', 250), ('profissao', 100)):
        if campo in dados:
            campos[campo] = texto(dados, campo, maximo)
    if 'email' in dados:
        campos['email'] = email_valido(texto(dados, 'email', 150).lower(), obrigatorio=False)
    return campos


def _parentesco(dados):
    valor = texto(dados, 'parentesco', 30).lower() if 'parentesco' in dados else None
    if valor and valor not in PARENTESCOS:
        raise ErroNegocio('Parentesco inválido')
    return valor


@app.route('/api/alunos/<int:aluno_id>/responsaveis', methods=['GET'])
@requer_papel(*STAFF)
def listar_responsaveis(aluno_id):
    aluno_ou_404(aluno_id)
    return jsonify(db.listar_responsaveis_aluno(aluno_id)), 200


@app.route('/api/alunos/<int:aluno_id>/responsaveis', methods=['POST'])
@requer_papel(*GESTAO)
def adicionar_responsavel(aluno_id):
    dados = corpo_json()
    responsavel_id = db.adicionar_responsavel_aluno(
        aluno_id, _dados_responsavel(dados, True), _parentesco(dados),
        booleano(dados.get('principal', False)), booleano(dados.get('financeiro', False)))
    auditar('adicionar_responsavel', 'alunos', aluno_id, str(responsavel_id))
    return jsonify({'sucesso': True, 'id': responsavel_id, 'mensagem': 'Responsável vinculado'}), 201


@app.route('/api/alunos/<int:aluno_id>/responsaveis/<int:responsavel_id>', methods=['PUT'])
@requer_papel(*GESTAO)
def editar_responsavel(aluno_id, responsavel_id):
    dados = corpo_json()
    if not db.atualizar_responsavel_aluno(
            aluno_id, responsavel_id, _dados_responsavel(dados, False), _parentesco(dados),
            booleano(dados['principal']) if 'principal' in dados else None,
            booleano(dados['financeiro']) if 'financeiro' in dados else None):
        return erro('Responsável não encontrado para este aluno', 404)
    auditar('editar_responsavel', 'alunos', aluno_id, str(responsavel_id))
    return jsonify({'sucesso': True, 'mensagem': 'Responsável atualizado'}), 200


@app.route('/api/alunos/<int:aluno_id>/responsaveis/<int:responsavel_id>', methods=['DELETE'])
@requer_papel(*GESTAO)
def remover_responsavel(aluno_id, responsavel_id):
    if not db.remover_responsavel_aluno(aluno_id, responsavel_id):
        return erro('Responsável não encontrado para este aluno', 404)
    auditar('remover_responsavel', 'alunos', aluno_id, str(responsavel_id))
    return jsonify({'sucesso': True, 'mensagem': 'Responsável desvinculado'}), 200


# ===== HISTÓRICO ESCOLAR E BOLETINS (INCLUSIVE RETROATIVOS) =====

def numero(valor, rotulo, minimo, maximo, inteiro_=False):
    if valor in (None, ''):
        return None
    try:
        convertido = int(valor) if inteiro_ else float(valor)
    except (TypeError, ValueError):
        raise ErroNegocio(f'{rotulo} inválido')
    if convertido != convertido or not minimo <= convertido <= maximo:
        raise ErroNegocio(f'{rotulo} deve estar entre {minimo} e {maximo}')
    return convertido


def _dados_historico(dados):
    ano = numero(dados.get('ano'), 'Ano', 1990, 2100, True)
    if ano is None:
        raise ErroNegocio('Ano é obrigatório')
    resultado = texto(dados, 'resultado', 20).lower()
    if resultado not in ('aprovado', 'reprovado', 'transferido'):
        raise ErroNegocio('Resultado inválido (aprovado, reprovado ou transferido)')
    cabecalho = {
        'ano': ano, 'serie_nome': texto(dados, 'serie_nome', 100, True, 'Série cursada'),
        'nivel_id': inteiro(dados['nivel_id'], 'Nível') if dados.get('nivel_id') not in (None, '') else None,
        'escola': texto(dados, 'escola', 150) or config.ESCOLA_NOME,
        'cidade_uf': texto(dados, 'cidade_uf', 80) or (config.ESCOLA_CIDADE_UF or None),
        'resultado': resultado,
        'media_geral': numero(dados.get('media_geral'), 'Média geral', 0, 10),
        'frequencia_percentual': numero(dados.get('frequencia_percentual'), 'Frequência', 0, 100),
        'dias_letivos': numero(dados.get('dias_letivos'), 'Dias letivos', 0, 400, True),
        'faltas': numero(dados.get('faltas'), 'Faltas', 0, 400, True),
        'carga_horaria_total': numero(dados.get('carga_horaria_total'), 'Carga horária', 0, 10000, True),
        'observacao': texto(dados, 'observacao', 500)}
    disciplinas = dados.get('disciplinas') or []
    if not isinstance(disciplinas, list) or len(disciplinas) > 40:
        raise ErroNegocio('Lista de disciplinas inválida')
    limpas = []
    for item in disciplinas:
        if not isinstance(item, dict):
            raise ErroNegocio('Disciplina inválida')
        nome = texto(item, 'disciplina', 100, True, 'Nome da disciplina')
        limpas.append({
            'disciplina': nome,
            **{b: numero(item.get(b), f'Nota {b.upper()}', 0, 10) for b in ('b1', 'b2', 'b3', 'b4')},
            'media_final': numero(item.get('media_final'), f'Média final de {nome}', 0, 10),
            'faltas': numero(item.get('faltas'), 'Faltas', 0, 400, True),
            'carga_horaria': numero(item.get('carga_horaria'), 'Carga horária', 0, 10000, True)})
    return cabecalho, limpas


@app.route('/api/alunos/<int:aluno_id>/historico', methods=['GET'])
@requer_papel(*STAFF, 'aluno')
def historico_do_aluno(aluno_id):
    aluno = aluno_ou_404(aluno_id)
    if not pode_acessar_aluno(g.usuario, aluno):
        return erro('Acesso negado', 403)
    return jsonify({'aluno': aluno, 'escola': config.ESCOLA_NOME, 'dados_escola': config.dados_escola(),
                    'responsaveis': db.listar_responsaveis_aluno(aluno_id),
                    'anos': db.historico_completo(aluno_id)}), 200


@app.route('/api/escola', methods=['GET'])
@requer_papel(*TODOS)
def dados_da_escola():
    return jsonify(config.dados_escola()), 200


@app.route('/api/alunos/<int:aluno_id>/ficha', methods=['GET'])
@requer_papel(*STAFF, 'professor', 'aluno')
def ficha_do_aluno(aluno_id):
    """Ficha individual, preenchida automaticamente com as notas e faltas lançadas pelos professores."""
    aluno = aluno_ou_404(aluno_id)
    if not pode_acessar_aluno(g.usuario, aluno):
        return erro('Acesso negado', 403)
    ano = request.args.get('ano', type=int)
    ficha = db.ficha_individual(aluno_id, ano)
    responsaveis = db.listar_responsaveis_aluno(aluno_id)
    dados_aluno = {k: aluno.get(k) for k in ('id', 'nome', 'matricula', 'data_nascimento', 'foto', 'situacao',
                                             'serie_nome')}
    if g.usuario['tipo'] in STAFF:
        dados_aluno.update({k: aluno.get(k) for k in ('cpf', 'endereco', 'telefone')})
    dados_aluno['responsaveis'] = [{'nome': r['nome'], 'parentesco': r['parentesco'], 'telefone': r['telefone'],
                                    'principal': bool(r['principal'])} for r in responsaveis]
    if not dados_aluno['responsaveis'] and aluno.get('responsavel'):
        dados_aluno['responsaveis'] = [{'nome': aluno['responsavel'], 'parentesco': None,
                                        'telefone': aluno.get('telefone'), 'principal': True}]
    return jsonify({'escola': config.dados_escola(), 'aluno': dados_aluno, 'ficha': ficha}), 200


@app.route('/api/alunos/<int:aluno_id>/boletim', methods=['GET'])
@requer_papel(*STAFF, 'aluno')
def boletim_do_aluno(aluno_id):
    aluno = aluno_ou_404(aluno_id)
    if not pode_acessar_aluno(g.usuario, aluno):
        return erro('Acesso negado', 403)
    ano = request.args.get('ano', type=int)
    anos = db.historico_completo(aluno_id)
    boletim = next((a for a in anos if a['ano'] == ano), None) if ano else (anos[-1] if anos else None)
    if not boletim:
        return erro('Nenhum boletim encontrado para o ano informado', 404)
    return jsonify({'aluno': aluno, 'escola': config.ESCOLA_NOME, 'dados_escola': config.dados_escola(),
                    'boletim': boletim}), 200


@app.route('/api/alunos/<int:aluno_id>/historico', methods=['POST'])
@requer_papel(*STAFF)
def criar_historico(aluno_id):
    cabecalho, disciplinas = _dados_historico(corpo_json())
    historico_id = db.salvar_historico(aluno_id, cabecalho, disciplinas)
    auditar('criar_historico', 'alunos', aluno_id, f"ano {cabecalho['ano']}")
    return jsonify({'sucesso': True, 'id': historico_id, 'mensagem': 'Histórico registrado'}), 201


def _historico_editavel(aluno_id, historico_id):
    historico = db.obter_historico(historico_id)
    if not historico or historico['aluno_id'] != aluno_id:
        return None, erro('Histórico não encontrado', 404)
    if historico['origem'] == 'sistema' and g.usuario['tipo'] != 'administrador':
        return None, erro('Históricos gerados pelo sistema só podem ser alterados pelo administrador', 403)
    return historico, None


@app.route('/api/alunos/<int:aluno_id>/historico/<int:historico_id>', methods=['PUT'])
@requer_papel(*STAFF)
def editar_historico(aluno_id, historico_id):
    historico, falha = _historico_editavel(aluno_id, historico_id)
    if falha:
        return falha
    cabecalho, disciplinas = _dados_historico(corpo_json())
    db.salvar_historico(aluno_id, cabecalho, disciplinas, historico_id)
    auditar('editar_historico', 'alunos', aluno_id, f"ano {cabecalho['ano']}")
    return jsonify({'sucesso': True, 'mensagem': 'Histórico atualizado'}), 200


@app.route('/api/alunos/<int:aluno_id>/historico/<int:historico_id>', methods=['DELETE'])
@requer_papel(*STAFF)
def excluir_historico(aluno_id, historico_id):
    historico, falha = _historico_editavel(aluno_id, historico_id)
    if falha:
        return falha
    db.excluir_historico(historico_id)
    auditar('excluir_historico', 'alunos', aluno_id, f"ano {historico['ano']}")
    return jsonify({'sucesso': True, 'mensagem': 'Histórico excluído'}), 200


if __name__ == '__main__':
    if config.PRODUCTION and not os.getenv('USAR_SERVIDOR_FLASK'):
        # Em produção (Render) "python app.py" passa a usar o Gunicorn, servidor próprio para
        # produção, mesmo que o Start Command do painel continue como "python app.py".
        import sys
        os.execv(sys.executable, [sys.executable, '-m', 'gunicorn', 'app:app',
                                  '--workers', os.getenv('WEB_CONCURRENCY', '2'), '--threads', '2',
                                  '--timeout', '120', '--bind', f'0.0.0.0:{config.PORT}'])
    app.run(debug=config.DEBUG, host=config.HOST, port=config.PORT)
