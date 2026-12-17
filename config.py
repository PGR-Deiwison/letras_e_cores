"""
Configurações do Sistema de Gestão Escolar
"""

import os
from datetime import timedelta
from dotenv import load_dotenv

# Carregar variáveis de ambiente do arquivo .env
load_dotenv()

# ===== CONFIGURAÇÕES DO BANCO DE DADOS =====
DATABASE_NAME = os.getenv('DATABASE_NAME', 'escola.db')
DATABASE_PATH = os.path.join(os.path.dirname(__file__), DATABASE_NAME)

# Em produção o banco DEVE ser PostgreSQL (Supabase). O disco do Render é apagado a cada
# reinício/deploy/hibernação, então um SQLite lá perde todos os dados.
DATABASE_URL = os.getenv('DATABASE_URL', '').strip()

# ===== AMBIENTE =====
# O Render define RENDER=true em todos os serviços: lá o modo produção é sempre ativado,
# para que o app nunca rode com chaves padrão públicas nem com banco em disco efêmero.
EM_RENDER = os.getenv('RENDER', '').lower() == 'true'
PRODUCTION = (os.getenv('FLASK_ENV', 'development').lower() == 'production'
              or os.getenv('PRODUCTION', 'False').lower() == 'true'
              or EM_RENDER)

# ===== CONFIGURAÇÕES DO FLASK =====
DEBUG = os.getenv('FLASK_DEBUG', 'False') == 'True' and not PRODUCTION
HOST = os.getenv('HOST', '0.0.0.0')
PORT = int(os.getenv('PORT', 5000))

# ===== CONFIGURAÇÕES DE SEGURANÇA =====
_SECRET_PADRAO = 'CHANGE_THIS_IN_PRODUCTION_KEY_2026'
_JWT_PADRAO = 'CHANGE_THIS_JWT_KEY_IN_PRODUCTION_2026'
_ADMIN_SENHA_PADRAO = 'Admin2026'

SECRET_KEY = os.getenv('SECRET_KEY', _SECRET_PADRAO)

# Criptografia de senhas
PASSWORD_ALGORITHM = 'bcrypt'

# CORS - Restrito a domínios específicos
CORS_ENABLED = True
# As páginas são servidas pelo próprio Flask (mesma origem), então o CORS só é necessário
# se outro domínio chamar a API. Em produção, sem CORS_ORIGINS, nenhuma outra origem é aceita.
CORS_ORIGINS = [o.strip() for o in os.getenv('CORS_ORIGINS', '' if PRODUCTION else 'http://localhost:5000').split(',')
                if o.strip()]
CORS_ALLOW_CREDENTIALS = os.getenv('CORS_ALLOW_CREDENTIALS', 'true').lower() == 'true'

# ===== CONFIGURAÇÕES DE SESSÃO (JWT) =====
JWT_SECRET_KEY = os.getenv('JWT_SECRET_KEY', _JWT_PADRAO)
JWT_ACCESS_TOKEN_EXPIRES = int(os.getenv('JWT_ACCESS_TOKEN_EXPIRES', 28800))  # 8 horas
SESSION_TIMEOUT = timedelta(seconds=JWT_ACCESS_TOKEN_EXPIRES)
SESSION_COOKIE_SECURE = PRODUCTION  # True apenas em HTTPS
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'

# ===== PROTEÇÃO CONTRA FORÇA BRUTA =====
LOGIN_MAX_FALHAS = int(os.getenv('LOGIN_MAX_FALHAS', 5))
LOGIN_BLOQUEIO_MINUTOS = int(os.getenv('LOGIN_BLOQUEIO_MINUTOS', 15))

# ===== CONFIGURAÇÕES DE ADMINISTRADOR =====
# Usadas apenas para criar o primeiro administrador; depois disso a senha fica no banco (hash)
# .strip(): um espaço ou quebra de linha colado sem querer no painel do Render gravava uma senha
# que ninguém conseguia digitar (a tela de login descarta espaços nas pontas).
ADMIN_EMAIL = os.getenv('ADMIN_EMAIL', 'admin@escola.com').strip().lower()
ADMIN_PASSWORD = os.getenv('ADMIN_PASSWORD', _ADMIN_SENHA_PADRAO).strip()
# Recuperação de acesso: com ADMIN_REDEFINIR_SENHA=sim, ao iniciar o sistema a conta ADMIN_EMAIL
# volta a ser administrador ativo com a senha ADMIN_PASSWORD (é criada se não existir) e os
# bloqueios de login dela são apagados. Depois de entrar, apague a variável no Render.
ADMIN_REDEFINIR_SENHA = os.getenv('ADMIN_REDEFINIR_SENHA', '').strip().lower() in ('sim', 'true', '1', 'yes')

# ===== RECUPERAÇÃO DE SENHA ("Esqueceu sua senha?") =====
RECUPERACAO_CODIGO_MINUTOS = int(os.getenv('RECUPERACAO_CODIGO_MINUTOS', 15))
RECUPERACAO_MAX_TENTATIVAS = 5        # tentativas de digitar o código antes de ele ser invalidado
RECUPERACAO_MAX_PEDIDOS = 5           # pedidos de código por pessoa/IP antes do bloqueio temporário

# Envio por email (SMTP). Ex.: Gmail -> SMTP_HOST=smtp.gmail.com, SMTP_PORTA=587, SMTP_USUARIO=conta@gmail.com,
# SMTP_SENHA=<senha de app do Google>. Email da HostGator -> SMTP_HOST=mail.seudominio.com.br, porta 465.
SMTP_HOST = os.getenv('SMTP_HOST', '').strip()
SMTP_PORTA = int(os.getenv('SMTP_PORTA', os.getenv('SMTP_PORT', 587)))
SMTP_USUARIO = os.getenv('SMTP_USUARIO', os.getenv('SMTP_USER', '')).strip()
SMTP_SENHA = os.getenv('SMTP_SENHA', os.getenv('SMTP_PASSWORD', '')).strip()
SMTP_REMETENTE = os.getenv('SMTP_REMETENTE', '').strip() or SMTP_USUARIO

# Envio por SMS (Twilio). Sem estas três variáveis a opção "celular" aparece desativada na tela.
TWILIO_ACCOUNT_SID = os.getenv('TWILIO_ACCOUNT_SID', '').strip()
TWILIO_AUTH_TOKEN = os.getenv('TWILIO_AUTH_TOKEN', '').strip()
TWILIO_NUMERO = os.getenv('TWILIO_NUMERO', '').strip()   # número de origem no formato +5582...

# ===== UPLOADS =====
FOTOS_DIR = os.getenv('FOTOS_DIR', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fotos_alunos'))
FOTO_MAX_BYTES = 2 * 1024 * 1024


def validar_configuracao_producao():
    """Impede subir em produção com chaves ou senha de administrador padrão."""
    problemas = []
    if SECRET_KEY == _SECRET_PADRAO or len(SECRET_KEY) < 32:
        problemas.append('SECRET_KEY (mínimo 32 caracteres, diferente do padrão)')
    if JWT_SECRET_KEY == _JWT_PADRAO or len(JWT_SECRET_KEY) < 32:
        problemas.append('JWT_SECRET_KEY (mínimo 32 caracteres, diferente do padrão)')
    if ADMIN_PASSWORD == _ADMIN_SENHA_PADRAO or len(ADMIN_PASSWORD) < 8:
        problemas.append('ADMIN_PASSWORD (mínimo 8 caracteres, diferente do padrão)')
    if not DATABASE_URL and os.getenv('PERMITIR_SQLITE_EM_PRODUCAO', '').lower() != 'true':
        problemas.append('DATABASE_URL (PostgreSQL do Supabase pelo pooler, porta 6543; '
                         'sem ela os dados seriam gravados no disco temporário e apagados)')
    if problemas:
        raise RuntimeError('Configuração insegura para produção. Defina: ' + '; '.join(problemas))

# ===== CONFIGURAÇÕES DE LOGGING =====
LOG_LEVEL = 'INFO'
LOG_FORMAT = '[%(asctime)s] %(levelname)s: %(message)s'
LOG_FILE = 'app.log'

# ===== CONFIGURAÇÕES DE VALIDAÇÃO =====
SENHA_MIN_LENGTH = 8  # professores e usuários administrativos
SENHA_MIN_LENGTH_ALUNO = 6
EMAIL_REGEX = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'

# ===== CONFIGURAÇÕES DE NEGÓCIO =====
BIMESTRES = [1, 2, 3, 4]
NOTA_MINIMA = 0
NOTA_MAXIMA = 10
FREQUENCIA_MINIMA_APROVACAO = 75  # Percentual
MEDIA_APROVACAO = float(os.getenv('MEDIA_APROVACAO', 6))

# ===== DADOS DA ESCOLA (usados nos históricos e documentos) =====
# Valores padrão tirados do histórico escolar oficial da escola; podem ser trocados pelas variáveis no Render.
ESCOLA_NOME = os.getenv('ESCOLA_NOME', 'Escola de Educação Básica Letras e Cores')
ESCOLA_SUBTITULO = os.getenv('ESCOLA_SUBTITULO', 'Educação Infantil e Ensino Fundamental I')
ESCOLA_CNPJ = os.getenv('ESCOLA_CNPJ', '45.437.159/0001-21')
ESCOLA_INEP = os.getenv('ESCOLA_INEP', '')                # código INEP / censo escolar
ESCOLA_AUTORIZACAO = os.getenv('ESCOLA_AUTORIZACAO',
                               'Proc. em tramitação E:01800 0000030052/2024/SEDUC SUSECOM')  # ato de autorização de funcionamento
ESCOLA_ENDERECO = os.getenv('ESCOLA_ENDERECO', 'Rua Beira Rio, 15 - Cruz das Almas')
ESCOLA_CIDADE_UF = os.getenv('ESCOLA_CIDADE_UF', 'Maceió/AL')
ESCOLA_CEP = os.getenv('ESCOLA_CEP', '57038-186')
ESCOLA_TELEFONE = os.getenv('ESCOLA_TELEFONE', '(82) 99385-8882')
ESCOLA_EMAIL = os.getenv('ESCOLA_EMAIL', '')
ESCOLA_LOGO = os.getenv('ESCOLA_LOGO', 'imagens/logo.png')
ESCOLA_BRASAO = os.getenv('ESCOLA_BRASAO', 'imagens/brasao-alagoas.png')  # brasão do estado (histórico)


def dados_escola():
    """Cabeçalho usado em todos os documentos emitidos (logo e dados da escola)."""
    return {'nome': ESCOLA_NOME, 'subtitulo': ESCOLA_SUBTITULO, 'cnpj': ESCOLA_CNPJ, 'inep': ESCOLA_INEP,
            'autorizacao': ESCOLA_AUTORIZACAO, 'endereco': ESCOLA_ENDERECO, 'cidade_uf': ESCOLA_CIDADE_UF,
            'cep': ESCOLA_CEP, 'telefone': ESCOLA_TELEFONE, 'email': ESCOLA_EMAIL, 'logo': ESCOLA_LOGO,
            'brasao': ESCOLA_BRASAO}

# ===== CONFIGURAÇÕES DE API =====
JSON_SORT_KEYS = False
JSONIFY_PRETTYPRINT_REGULAR = True
API_TIMEOUT = 30  # segundos

# ===== CONFIGURAÇÕES DE PERFORMANCE =====
DATABASE_CONNECTION_TIMEOUT = 10  # segundos
DB_POOL_MIN = int(os.getenv('DB_POOL_MIN', 1))
DB_POOL_MAX = int(os.getenv('DB_POOL_MAX', 5))
CACHE_ENABLED = False
CACHE_TIMEOUT = 300  # segundos

# ===== IMPRESSÃO DE CONFIGURAÇÕES =====
if __name__ == '__main__':
    print("Configurações do Sistema:")
    print(f"  Database: {DATABASE_PATH}")
    print(f"  Server: {HOST}:{PORT}")
    print(f"  Debug: {DEBUG}")
    print(f"  Production: {PRODUCTION}")
