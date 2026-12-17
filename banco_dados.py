"""
Camada de dados do sistema de gestão escolar.

Suporta SQLite (desenvolvimento) e PostgreSQL/Supabase (produção) com uma única
implementação: as consultas usam o placeholder '?' e são convertidas
automaticamente para '%s' quando o banco é PostgreSQL. Todas as consultas
retornam dicionários (nunca tuplas) e nunca expõem hashes de senha.
"""

import hmac
import os
import random
import re
import sqlite3
import string
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import bcrypt

from academico import (COLUNAS_ACADEMICO, INDICES_ACADEMICO, TABELAS_ACADEMICO, AcademicoMixin)
from comum import (ERROS_INTEGRIDADE, PSYCOPG2_AVAILABLE, ErroNegocio, ErroPendencias,  # noqa: F401
                   agora as _agora, linha as _linha, nulo as _nulo, ts as _ts)

if PSYCOPG2_AVAILABLE:
    import psycopg2
    import psycopg2.pool
    from psycopg2.extras import RealDictCursor

try:
    import config as _config
    _POOL_MIN = getattr(_config, 'DB_POOL_MIN', 1)
    _POOL_MAX = getattr(_config, 'DB_POOL_MAX', 5)
    _TIMEOUT_CONEXAO = int(getattr(_config, 'DATABASE_CONNECTION_TIMEOUT', 10))
except ImportError:  # pragma: no cover
    _POOL_MIN, _POOL_MAX, _TIMEOUT_CONEXAO = 1, 5, 10

PAPEIS_STAFF = ('administrador', 'secretaria', 'coordenador')

class _Transacao:
    """Executa várias operações na mesma conexão/transação."""

    def __init__(self, banco: 'BancoDados', cursor: Any):
        self._banco = banco
        self._cursor = cursor

    def executar(self, sql: str, params: tuple = ()) -> int:
        self._cursor.execute(self._banco._sql(sql), tuple(params))
        return self._cursor.rowcount

    def inserir(self, sql: str, params: tuple = ()) -> int:
        if self._banco.usar_postgresql:
            self._cursor.execute(self._banco._sql(sql) + ' RETURNING id', tuple(params))
            return self._cursor.fetchone()['id']
        self._cursor.execute(sql, tuple(params))
        return self._cursor.lastrowid

    def consultar(self, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
        self._cursor.execute(self._banco._sql(sql), tuple(params))
        return [_linha(r) for r in self._cursor.fetchall()]

    def um(self, sql: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
        linhas = self.consultar(sql, params)
        return linhas[0] if linhas else None


# Cada tabela usa {PK}, {TS} e {TRUE}, preenchidos conforme o banco em uso.
_TABELAS = [
    '''CREATE TABLE IF NOT EXISTS professores (
        id {PK},
        nome TEXT NOT NULL,
        email TEXT UNIQUE NOT NULL,
        senha TEXT NOT NULL,
        cpf TEXT,
        data_nascimento DATE,
        celular TEXT,
        endereco TEXT,
        foto TEXT,
        data_cadastro {TS} DEFAULT CURRENT_TIMESTAMP
    )''',
    '''CREATE TABLE IF NOT EXISTS series (
        id {PK},
        nome TEXT NOT NULL,
        ano INTEGER NOT NULL,
        descricao TEXT,
        data_cadastro {TS} DEFAULT CURRENT_TIMESTAMP
    )''',
    '''CREATE TABLE IF NOT EXISTS alunos (
        id {PK},
        nome TEXT NOT NULL,
        email TEXT,
        matricula TEXT UNIQUE NOT NULL,
        cpf TEXT UNIQUE,
        cpf_responsavel TEXT,
        endereco TEXT,
        senha TEXT,
        serie_id INTEGER NOT NULL REFERENCES series(id),
        data_nascimento DATE,
        responsavel TEXT,
        telefone TEXT,
        foto TEXT,
        data_cadastro {TS} DEFAULT CURRENT_TIMESTAMP
    )''',
    '''CREATE TABLE IF NOT EXISTS frequencia (
        id {PK},
        aluno_id INTEGER NOT NULL REFERENCES alunos(id),
        data DATE NOT NULL,
        presente BOOLEAN DEFAULT {TRUE},
        observacao TEXT,
        data_registro {TS} DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(aluno_id, data)
    )''',
    '''CREATE TABLE IF NOT EXISTS notas (
        id {PK},
        aluno_id INTEGER NOT NULL REFERENCES alunos(id),
        professor_id INTEGER NOT NULL,
        disciplina TEXT NOT NULL,
        nota REAL,
        bimestre INTEGER NOT NULL,
        data_registro {TS} DEFAULT CURRENT_TIMESTAMP,
        observacao TEXT,
        avm REAL,
        avb REAL,
        rec REAL,
        mb REAL
    )''',
    '''CREATE TABLE IF NOT EXISTS disciplinas (
        id {PK},
        nome TEXT UNIQUE NOT NULL,
        descricao TEXT,
        data_cadastro {TS} DEFAULT CURRENT_TIMESTAMP
    )''',
    '''CREATE TABLE IF NOT EXISTS professor_disciplina (
        id {PK},
        professor_id INTEGER NOT NULL REFERENCES professores(id),
        disciplina_id INTEGER NOT NULL REFERENCES disciplinas(id),
        data_cadastro {TS} DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(professor_id, disciplina_id)
    )''',
    '''CREATE TABLE IF NOT EXISTS professor_serie (
        id {PK},
        professor_id INTEGER NOT NULL REFERENCES professores(id),
        serie_id INTEGER NOT NULL REFERENCES series(id),
        data_cadastro {TS} DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(professor_id, serie_id)
    )''',
    '''CREATE TABLE IF NOT EXISTS professor_disciplina_serie (
        id {PK},
        professor_id INTEGER NOT NULL REFERENCES professores(id),
        disciplina_id INTEGER NOT NULL REFERENCES disciplinas(id),
        serie_id INTEGER NOT NULL REFERENCES series(id),
        data_cadastro {TS} DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(professor_id, disciplina_id, serie_id)
    )''',
    '''CREATE TABLE IF NOT EXISTS atividades (
        id {PK},
        serie_id INTEGER NOT NULL REFERENCES series(id),
        professor_id INTEGER NOT NULL,
        titulo TEXT NOT NULL,
        descricao TEXT,
        data_criacao DATE,
        data_entrega DATE,
        status TEXT DEFAULT 'ativa',
        data_registro {TS} DEFAULT CURRENT_TIMESTAMP
    )''',
    # Arquivo morto: "id" guarda o id original do registro excluído
    '''CREATE TABLE IF NOT EXISTS professores_mortos (
        id INTEGER PRIMARY KEY,
        nome TEXT NOT NULL,
        email TEXT NOT NULL,
        senha TEXT,
        cpf TEXT,
        data_nascimento DATE,
        celular TEXT,
        endereco TEXT,
        foto TEXT,
        data_cadastro {TS},
        data_exclusao {TS} DEFAULT CURRENT_TIMESTAMP,
        motivo_exclusao TEXT
    )''',
    '''CREATE TABLE IF NOT EXISTS alunos_mortos (
        id INTEGER PRIMARY KEY,
        nome TEXT NOT NULL,
        email TEXT,
        matricula TEXT NOT NULL,
        cpf TEXT,
        cpf_responsavel TEXT,
        endereco TEXT,
        senha TEXT,
        serie_id INTEGER,
        data_nascimento DATE,
        responsavel TEXT,
        telefone TEXT,
        foto TEXT,
        data_cadastro {TS},
        data_exclusao {TS} DEFAULT CURRENT_TIMESTAMP,
        motivo_exclusao TEXT
    )''',
    '''CREATE TABLE IF NOT EXISTS frequencia_morta (
        id INTEGER PRIMARY KEY,
        aluno_id INTEGER NOT NULL,
        data DATE NOT NULL,
        presente BOOLEAN DEFAULT {TRUE},
        observacao TEXT,
        data_registro {TS}
    )''',
    '''CREATE TABLE IF NOT EXISTS notas_mortas (
        id INTEGER PRIMARY KEY,
        aluno_id INTEGER NOT NULL,
        professor_id INTEGER NOT NULL,
        disciplina TEXT NOT NULL,
        nota REAL,
        bimestre INTEGER NOT NULL,
        data_registro {TS},
        observacao TEXT,
        avm REAL,
        avb REAL,
        rec REAL,
        mb REAL
    )''',
    # Usuários administrativos: administrador, secretaria e coordenador
    '''CREATE TABLE IF NOT EXISTS usuarios (
        id {PK},
        nome TEXT NOT NULL,
        email TEXT UNIQUE NOT NULL,
        senha TEXT NOT NULL,
        papel TEXT NOT NULL,
        celular TEXT,
        ativo BOOLEAN DEFAULT {TRUE},
        ultimo_login {TS},
        data_cadastro {TS} DEFAULT CURRENT_TIMESTAMP
    )''',
    '''CREATE TABLE IF NOT EXISTS tokens_revogados (
        jti TEXT PRIMARY KEY,
        expira_em {TS} NOT NULL
    )''',
    '''CREATE TABLE IF NOT EXISTS recuperacao_senha (
        id {PK},
        tipo TEXT NOT NULL,
        usuario_id INTEGER NOT NULL,
        canal TEXT NOT NULL,
        codigo_hash TEXT NOT NULL,
        expira_em {TS} NOT NULL,
        tentativas INTEGER NOT NULL DEFAULT 0,
        usado INTEGER NOT NULL DEFAULT 0,
        data_cadastro {TS} DEFAULT CURRENT_TIMESTAMP
    )''',
    '''CREATE TABLE IF NOT EXISTS login_tentativas (
        chave TEXT PRIMARY KEY,
        falhas INTEGER NOT NULL DEFAULT 0,
        bloqueado_ate {TS}
    )''',
    '''CREATE TABLE IF NOT EXISTS auditoria (
        id {PK},
        usuario_tipo TEXT,
        usuario_id INTEGER,
        acao TEXT NOT NULL,
        entidade TEXT,
        entidade_id TEXT,
        detalhes TEXT,
        ip TEXT,
        data_registro {TS} DEFAULT CURRENT_TIMESTAMP
    )''',
    # Fotos e outros arquivos enviados: ficam no banco para não sumirem quando o
    # disco temporário do servidor (Render) é apagado.
    # Site público: eventos e equipe de apoio cadastrados pela escola no painel
    '''CREATE TABLE IF NOT EXISTS eventos (
        id {PK},
        titulo TEXT NOT NULL,
        descricao TEXT,
        data DATE NOT NULL,
        horario TEXT,
        data_cadastro {TS} DEFAULT CURRENT_TIMESTAMP
    )''',
    '''CREATE TABLE IF NOT EXISTS equipe_apoio (
        id {PK},
        nome TEXT NOT NULL,
        funcao TEXT NOT NULL,
        data_cadastro {TS} DEFAULT CURRENT_TIMESTAMP
    )''',
    '''CREATE TABLE IF NOT EXISTS arquivos (
        nome TEXT PRIMARY KEY,
        tipo TEXT NOT NULL,
        conteudo {BLOB} NOT NULL,
        data_registro {TS} DEFAULT CURRENT_TIMESTAMP
    )''',
]

_INDICES = [
    'CREATE INDEX IF NOT EXISTS idx_alunos_serie ON alunos(serie_id)',
    'CREATE INDEX IF NOT EXISTS idx_frequencia_aluno ON frequencia(aluno_id)',
    'CREATE INDEX IF NOT EXISTS idx_frequencia_data ON frequencia(data)',
    'CREATE INDEX IF NOT EXISTS idx_notas_aluno ON notas(aluno_id)',
    'CREATE INDEX IF NOT EXISTS idx_notas_aluno_disc ON notas(aluno_id, disciplina, bimestre)',
    'CREATE INDEX IF NOT EXISTS idx_notas_professor ON notas(professor_id)',
    'CREATE INDEX IF NOT EXISTS idx_prof_disciplina ON professor_disciplina(professor_id)',
    'CREATE INDEX IF NOT EXISTS idx_prof_serie ON professor_serie(professor_id)',
    'CREATE INDEX IF NOT EXISTS idx_atividades_serie ON atividades(serie_id)',
    'CREATE INDEX IF NOT EXISTS idx_auditoria_data ON auditoria(data_registro)',
]

# Colunas que bancos criados em versões anteriores podem não ter
_COLUNAS_BASE = {
    'usuarios': {'celular': 'TEXT'},
    # Como o professor aparece na página Equipe do site: 'turma', 'materia' ou 'oculto'
    'professores': {'site_exibicao': "TEXT DEFAULT 'turma'"},
    'alunos': {'foto': 'TEXT'},
    'alunos_mortos': {'senha': 'TEXT', 'foto': 'TEXT'},
    'professores_mortos': {'senha': 'TEXT'},
    'notas': {'avm': 'REAL', 'avb': 'REAL', 'rec': 'REAL', 'mb': 'REAL'},
    'notas_mortas': {'avm': 'REAL', 'avb': 'REAL', 'rec': 'REAL', 'mb': 'REAL'},
}

_COLUNAS_MIGRACAO = {tabela: {**_COLUNAS_BASE.get(tabela, {}), **COLUNAS_ACADEMICO.get(tabela, {})}
                     for tabela in {*_COLUNAS_BASE, *COLUNAS_ACADEMICO}}

_CAMPOS_PROFESSOR = ('id', 'nome', 'email', 'cpf', 'data_nascimento', 'celular',
                     'endereco', 'foto', 'site_exibicao', 'data_cadastro')

EXIBICOES_SITE = ('turma', 'materia', 'oculto')
_CAMPOS_ALUNO = ('a.id', 'a.nome', 'a.email', 'a.matricula', 'a.cpf', 'a.cpf_responsavel',
                 'a.endereco', 'a.serie_id', 'a.data_nascimento', 'a.responsavel',
                 'a.telefone', 'a.foto', 'a.situacao', 'a.naturalidade', 'a.data_cadastro')


class BancoDados(AcademicoMixin):
    def __init__(self, arquivo_db: str = 'escola.db', database_url: Optional[str] = None):
        """Usa PostgreSQL quando DATABASE_URL está definida; caso contrário, SQLite."""
        self.arquivo_db = arquivo_db
        self.database_url = database_url if database_url is not None else os.environ.get('DATABASE_URL')
        if self.database_url and not PSYCOPG2_AVAILABLE:
            raise RuntimeError('DATABASE_URL definida, mas o psycopg2 não está instalado.')
        self.usar_postgresql = bool(self.database_url)
        self._pool = None
        self._pool_pid = None
        self._pool_lock = threading.Lock()
        self.criar_banco_dados()

    # ===== CONEXÃO =====

    def _obter_pool(self):
        """Pool de conexões PostgreSQL por processo (cada worker do gunicorn tem o seu)."""
        pid = os.getpid()
        if self._pool is None or self._pool_pid != pid:
            with self._pool_lock:
                if self._pool is None or self._pool_pid != pid:
                    self._pool = psycopg2.pool.ThreadedConnectionPool(
                        _POOL_MIN, max(_POOL_MIN, _POOL_MAX), self.database_url,
                        cursor_factory=RealDictCursor, connect_timeout=_TIMEOUT_CONEXAO,
                        keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=3,
                        application_name='letras_e_cores')
                    self._pool_pid = pid
        return self._pool

    def conexao(self):
        """Conexão avulsa (fora do pool). Quem chama deve fechá-la."""
        if self.usar_postgresql:
            return psycopg2.connect(self.database_url, cursor_factory=RealDictCursor,
                                    connect_timeout=_TIMEOUT_CONEXAO)
        return self._conexao_sqlite()

    def _conexao_sqlite(self):
        conn = sqlite3.connect(self.arquivo_db, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute('PRAGMA journal_mode=WAL')
        except sqlite3.DatabaseError:
            pass
        return conn

    def _sql(self, sql: str) -> str:
        return sql.replace('?', '%s') if self.usar_postgresql else sql

    def _ddl(self, texto: str) -> str:
        if self.usar_postgresql:
            return texto.format(PK='SERIAL PRIMARY KEY', TS='TIMESTAMP', TRUE='TRUE', FALSE='FALSE',
                                BLOB='BYTEA')
        return texto.format(PK='INTEGER PRIMARY KEY AUTOINCREMENT', TS='DATETIME', TRUE='1', FALSE='0',
                            BLOB='BLOB')

    @contextmanager
    def transacao(self):
        """Abre uma transação: confirma ao sair, desfaz se ocorrer exceção."""
        if not self.usar_postgresql:
            conn = self._conexao_sqlite()
            try:
                yield _Transacao(self, conn.cursor())
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
            return

        pool = self._obter_pool()
        conn = pool.getconn()
        if conn.closed:  # o servidor/pooler encerrou a conexão ociosa
            pool.putconn(conn, close=True)
            conn = pool.getconn()
        descartar = False
        try:
            yield _Transacao(self, conn.cursor())
            conn.commit()
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            descartar = True
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001 - conexão já está quebrada
                pass
            raise
        except Exception:
            conn.rollback()
            raise
        finally:
            pool.putconn(conn, close=descartar or bool(conn.closed))

    def verificar_conexao(self) -> bool:
        """Usado pelo /api/health: confirma que o banco responde.

        Lê uma tabela de verdade (e não só ``SELECT 1``) para que o acesso conte como uso
        do banco: o Supabase gratuito pausa o projeto após 7 dias sem atividade, e o
        workflow ``manter-ativo.yml`` chama este endpoint periodicamente para evitar isso.
        """
        return self.um('SELECT COUNT(*) AS total FROM usuarios') is not None

    def consultar(self, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
        with self.transacao() as t:
            return t.consultar(sql, params)

    def um(self, sql: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
        with self.transacao() as t:
            return t.um(sql, params)

    def executar(self, sql: str, params: tuple = ()) -> int:
        with self.transacao() as t:
            return t.executar(sql, params)

    def _colunas(self, t: _Transacao, tabela: str) -> List[str]:
        if self.usar_postgresql:
            linhas = t.consultar(
                'SELECT column_name AS nome FROM information_schema.columns '
                'WHERE table_name = ? AND table_schema = current_schema()', (tabela,))
        else:
            linhas = [{'nome': r['name']} for r in t.consultar(f'PRAGMA table_info({tabela})')]
        return [r['nome'] for r in linhas]

    # ===== SCHEMA E MIGRAÇÕES =====

    def criar_banco_dados(self):
        """Cria as tabelas que faltam e adiciona colunas novas (idempotente)."""
        with self.transacao() as t:
            if self.usar_postgresql:
                # Evita corrida entre workers do gunicorn criando tabelas ao mesmo tempo
                t.executar('SELECT pg_advisory_xact_lock(84211)')
            for ddl in _TABELAS + TABELAS_ACADEMICO:
                t.executar(self._ddl(ddl))
            for tabela, colunas in _COLUNAS_MIGRACAO.items():
                existentes = self._colunas(t, tabela)
                for coluna, tipo in colunas.items():
                    if coluna not in existentes:
                        t.executar(f'ALTER TABLE {tabela} ADD COLUMN {coluna} {tipo}')
            for indice in _INDICES + INDICES_ACADEMICO:
                t.executar(indice)
            self._executar_migracoes(t)

    # ===== SENHAS =====

    def hash_senha(self, senha: str) -> str:
        return bcrypt.hashpw(senha.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

    def verificar_senha(self, senha: str, hash_armazenado: Optional[str]) -> bool:
        if not hash_armazenado:
            return False
        try:
            return bcrypt.checkpw(senha.encode('utf-8'), hash_armazenado.encode('utf-8'))
        except Exception:
            return False

    _TABELA_POR_TIPO = {
        'professor': 'professores', 'aluno': 'alunos',
        'administrador': 'usuarios', 'secretaria': 'usuarios', 'coordenador': 'usuarios',
    }

    def usuario_existe(self, tipo: str, usuario_id: int) -> bool:
        """Confirma que a conta do token ainda existe (e está ativa, no caso de staff)."""
        tabela = self._TABELA_POR_TIPO.get(tipo)
        if not tabela:
            return False
        sql = f'SELECT id FROM {tabela} WHERE id = ?'
        params: tuple = (usuario_id,)
        if tabela == 'usuarios':
            sql += ' AND ativo = ? AND papel = ?'
            params += (True, tipo)
        return self.um(sql, params) is not None

    def verificar_senha_usuario(self, tipo: str, usuario_id: int, senha: str) -> bool:
        tabela = self._TABELA_POR_TIPO[tipo]
        registro = self.um(f'SELECT senha FROM {tabela} WHERE id = ?', (usuario_id,))
        return bool(registro) and self.verificar_senha(senha, registro['senha'])

    def alterar_senha(self, tipo: str, usuario_id: int, nova_senha: str) -> bool:
        tabela = self._TABELA_POR_TIPO[tipo]
        return self.executar(f'UPDATE {tabela} SET senha = ? WHERE id = ?',
                             (self.hash_senha(nova_senha), usuario_id)) > 0

    # ===== USUÁRIOS ADMINISTRATIVOS (administrador, secretaria, coordenador) =====

    def garantir_administrador_inicial(self, email: str, senha: str, nome: str = 'Administrador') -> Optional[int]:
        """Cria o primeiro administrador se ainda não existir nenhum."""
        existente = self.um("SELECT id FROM usuarios WHERE papel = 'administrador'")
        if existente:
            return None
        return self.criar_usuario(nome, email, senha, 'administrador')

    def criar_usuario(self, nome: str, email: str, senha: str, papel: str, celular: str = '') -> int:
        if papel not in PAPEIS_STAFF:
            raise ErroNegocio('Perfil inválido')
        try:
            with self.transacao() as t:
                return t.inserir(
                    'INSERT INTO usuarios (nome, email, senha, papel, celular) VALUES (?, ?, ?, ?, ?)',
                    (nome, email.lower(), self.hash_senha(senha), papel, _nulo(celular)))
        except ERROS_INTEGRIDADE:
            raise ErroNegocio('Email já cadastrado')

    def redefinir_administrador(self, email: str, senha: str, nome: str = 'Administrador') -> int:
        """Recuperação de acesso pelo Render (ADMIN_REDEFINIR_SENHA): a conta `email` volta a ser
        administrador ativo com a senha informada; é criada se ainda não existir."""
        email = email.strip().lower()
        with self.transacao() as t:
            existente = t.um('SELECT id FROM usuarios WHERE email = ?', (email,))
            if existente:
                t.executar('UPDATE usuarios SET senha = ?, papel = ?, ativo = ? WHERE id = ?',
                           (self.hash_senha(senha), 'administrador', True, existente['id']))
                usuario_id = existente['id']
            else:
                usuario_id = t.inserir('INSERT INTO usuarios (nome, email, senha, papel) VALUES (?, ?, ?, ?)',
                                       (nome, email, self.hash_senha(senha), 'administrador'))
            t.executar('DELETE FROM login_tentativas WHERE chave LIKE ?', (f'%|{email}',))
        return usuario_id

    def listar_usuarios(self) -> List[Dict]:
        return self.consultar('SELECT id, nome, email, celular, papel, ativo, ultimo_login, data_cadastro '
                              'FROM usuarios ORDER BY nome')

    def obter_usuario_por_id(self, usuario_id: int) -> Optional[Dict]:
        return self.um('SELECT id, nome, email, papel, ativo, ultimo_login, data_cadastro '
                       'FROM usuarios WHERE id = ?', (usuario_id,))

    def _ultimo_admin_ativo(self, t: _Transacao, usuario_id: int) -> bool:
        outros = t.um("SELECT COUNT(*) AS total FROM usuarios "
                      "WHERE papel = 'administrador' AND ativo = ? AND id != ?",
                      (True, usuario_id))
        return outros['total'] == 0

    def atualizar_usuario(self, usuario_id: int, nome=None, email=None, senha=None,
                          papel=None, ativo=None, celular=None) -> bool:
        if papel is not None and papel not in PAPEIS_STAFF:
            raise ErroNegocio('Perfil inválido')
        campos, valores = [], []
        if _nulo(nome):
            campos.append('nome = ?'); valores.append(nome.strip())
        if _nulo(email):
            campos.append('email = ?'); valores.append(email.strip().lower())
        if _nulo(senha):
            campos.append('senha = ?'); valores.append(self.hash_senha(senha))
        if papel is not None:
            campos.append('papel = ?'); valores.append(papel)
        if celular is not None:
            campos.append('celular = ?'); valores.append(_nulo(celular))
        if ativo is not None:
            campos.append('ativo = ?'); valores.append(bool(ativo))
        if not campos:
            return False
        try:
            with self.transacao() as t:
                atual = t.um('SELECT papel, ativo FROM usuarios WHERE id = ?', (usuario_id,))
                if not atual:
                    return False
                perde_admin = atual['papel'] == 'administrador' and (
                    (papel is not None and papel != 'administrador') or ativo is False)
                if perde_admin and self._ultimo_admin_ativo(t, usuario_id):
                    raise ErroNegocio('Não é possível remover ou desativar o último administrador')
                return t.executar(f"UPDATE usuarios SET {', '.join(campos)} WHERE id = ?",
                                  tuple(valores) + (usuario_id,)) > 0
        except ERROS_INTEGRIDADE:
            raise ErroNegocio('Email já cadastrado')

    def excluir_usuario(self, usuario_id: int) -> bool:
        with self.transacao() as t:
            atual = t.um('SELECT papel FROM usuarios WHERE id = ?', (usuario_id,))
            if not atual:
                return False
            if atual['papel'] == 'administrador' and self._ultimo_admin_ativo(t, usuario_id):
                raise ErroNegocio('Não é possível excluir o último administrador')
            return t.executar('DELETE FROM usuarios WHERE id = ?', (usuario_id,)) > 0

    def verificar_login_usuario(self, email: str, senha: str, papel: Optional[str] = None) -> Optional[Dict]:
        """Valida credenciais de administrador/secretaria/coordenador."""
        usuario = self.um('SELECT id, nome, email, senha, papel, ativo FROM usuarios WHERE email = ?',
                          (email.strip().lower(),))
        if not usuario or not usuario['ativo'] or not self.verificar_senha(senha, usuario['senha']):
            return None
        if papel and usuario['papel'] != papel:
            return None
        self.executar('UPDATE usuarios SET ultimo_login = ? WHERE id = ?', (_ts(_agora()), usuario['id']))
        return {k: usuario[k] for k in ('id', 'nome', 'email', 'papel')}

    # ===== SEGURANÇA: BLOQUEIO DE LOGIN, TOKENS REVOGADOS E AUDITORIA =====

    def segundos_bloqueio_login(self, chave: str) -> int:
        registro = self.um('SELECT bloqueado_ate FROM login_tentativas WHERE chave = ?', (chave,))
        if not registro or not registro['bloqueado_ate']:
            return 0
        restante = (datetime.fromisoformat(registro['bloqueado_ate']) - _agora()).total_seconds()
        return max(0, int(restante))

    def registrar_falha_login(self, chave: str, max_falhas: int = 5, minutos_bloqueio: int = 15):
        with self.transacao() as t:
            registro = t.um('SELECT falhas, bloqueado_ate FROM login_tentativas WHERE chave = ?', (chave,))
            if not registro:
                falhas, bloqueio = 1, None
                t.executar('INSERT INTO login_tentativas (chave, falhas) VALUES (?, ?)', (chave, falhas))
            else:
                falhas = registro['falhas'] + 1
                bloqueio = None
            if falhas >= max_falhas:
                bloqueio = _ts(_agora() + timedelta(minutes=minutos_bloqueio))
                falhas = 0
            t.executar('UPDATE login_tentativas SET falhas = ?, bloqueado_ate = ? WHERE chave = ?',
                       (falhas, bloqueio, chave))

    def limpar_falhas_login(self, chave: str):
        self.executar('DELETE FROM login_tentativas WHERE chave = ?', (chave,))

    # ===== RECUPERAÇÃO DE SENHA POR CÓDIGO (email ou celular) =====

    def conta_para_recuperacao(self, tipo: str, identificador: str) -> Optional[Dict]:
        """Conta ativa do perfil escolhido, com o email e o celular para onde o código pode ir.
        Professores e equipe usam o email; alunos, a matrícula (o celular é o telefone do responsável)."""
        identificador = identificador.strip()
        if tipo in PAPEIS_STAFF:
            conta = self.um('SELECT id, nome, email, celular, papel FROM usuarios WHERE email = ? AND ativo = ?',
                            (identificador.lower(), True))
            if not conta:
                return None
            tipo = conta['papel']   # como no login, qualquer perfil da equipe serve para achar a conta
        elif tipo == 'professor':
            conta = self.um('SELECT id, nome, email, celular FROM professores WHERE email = ?',
                            (identificador.lower(),))
        elif tipo == 'aluno':
            conta = self.um('SELECT id, nome, email, telefone AS celular FROM alunos WHERE matricula = ?',
                            (identificador.upper(),))
        else:
            return None
        if not conta:
            return None
        return {'tipo': tipo, 'id': conta['id'], 'nome': conta['nome'],
                'email': conta['email'] or '', 'celular': conta['celular'] or ''}

    def criar_codigo_recuperacao(self, tipo: str, usuario_id: int, canal: str, codigo_hash: str,
                                 minutos: int) -> None:
        """Guarda só o hash do código. Um pedido novo invalida os códigos anteriores da conta."""
        with self.transacao() as t:
            t.executar('DELETE FROM recuperacao_senha WHERE expira_em < ?', (_ts(_agora()),))
            t.executar('UPDATE recuperacao_senha SET usado = 1 WHERE tipo = ? AND usuario_id = ?',
                       (tipo, usuario_id))
            t.executar('INSERT INTO recuperacao_senha (tipo, usuario_id, canal, codigo_hash, expira_em) '
                       'VALUES (?, ?, ?, ?, ?)',
                       (tipo, usuario_id, canal, codigo_hash, _ts(_agora() + timedelta(minutes=minutos))))

    def redefinir_senha_com_codigo(self, tipo: str, usuario_id: int, codigo_hash: str, nova_senha: str,
                                   max_tentativas: int) -> bool:
        """Confere o código mais recente da conta e, se estiver certo e no prazo, troca a senha."""
        with self.transacao() as t:
            pedido = t.um('SELECT id, codigo_hash, expira_em, tentativas FROM recuperacao_senha '
                          'WHERE tipo = ? AND usuario_id = ? AND usado = 0 ORDER BY id DESC',
                          (tipo, usuario_id))
            if not pedido or datetime.fromisoformat(str(pedido['expira_em'])) < _agora():
                return False
            if pedido['tentativas'] >= max_tentativas:
                return False
            if not hmac.compare_digest(pedido['codigo_hash'], codigo_hash):
                tentativas = pedido['tentativas'] + 1
                t.executar('UPDATE recuperacao_senha SET tentativas = ?, usado = ? WHERE id = ?',
                           (tentativas, 1 if tentativas >= max_tentativas else 0, pedido['id']))
                return False
            t.executar('UPDATE recuperacao_senha SET usado = 1 WHERE tipo = ? AND usuario_id = ?',
                       (tipo, usuario_id))
            tabela = self._TABELA_POR_TIPO[tipo]
            t.executar(f'UPDATE {tabela} SET senha = ? WHERE id = ?', (self.hash_senha(nova_senha), usuario_id))
        return True

    def revogar_token(self, jti: str, expira_em: datetime):
        with self.transacao() as t:
            t.executar('DELETE FROM tokens_revogados WHERE expira_em < ?', (_ts(_agora()),))
            if not t.um('SELECT jti FROM tokens_revogados WHERE jti = ?', (jti,)):
                t.executar('INSERT INTO tokens_revogados (jti, expira_em) VALUES (?, ?)',
                           (jti, _ts(expira_em)))

    def token_revogado(self, jti: str) -> bool:
        return self.um('SELECT jti FROM tokens_revogados WHERE jti = ?', (jti,)) is not None

    def registrar_auditoria(self, usuario_tipo: Optional[str], usuario_id: Optional[int], acao: str,
                            entidade: str = '', entidade_id: Any = None, detalhes: str = '',
                            ip: str = ''):
        """Nunca interrompe a operação principal se o log falhar."""
        try:
            self.executar(
                'INSERT INTO auditoria (usuario_tipo, usuario_id, acao, entidade, entidade_id, detalhes, ip) '
                'VALUES (?, ?, ?, ?, ?, ?, ?)',
                (usuario_tipo, usuario_id, acao, entidade,
                 None if entidade_id is None else str(entidade_id), detalhes, ip))
        except Exception as e:
            print(f'Falha ao registrar auditoria: {e}')

    def listar_auditoria(self, limite: int = 200) -> List[Dict]:
        return self.consultar('SELECT * FROM auditoria ORDER BY id DESC LIMIT ?', (int(limite),))

    # ===== PROFESSORES =====

    def adicionar_professor(self, nome: str, email: str, senha: str, cpf: str = '',
                            data_nascimento: str = '', celular: str = '', endereco: str = '',
                            foto: str = '', site_exibicao: str = 'turma') -> int:
        try:
            with self.transacao() as t:
                return t.inserir(
                    '''INSERT INTO professores (nome, email, senha, cpf, data_nascimento, celular, endereco, foto,
                                                site_exibicao)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                    (nome, email.lower(), self.hash_senha(senha), _nulo(cpf), _nulo(data_nascimento),
                     _nulo(celular), _nulo(endereco), _nulo(foto), site_exibicao or 'turma'))
        except ERROS_INTEGRIDADE:
            raise ErroNegocio('Email já cadastrado')

    def atualizar_professor(self, professor_id: int, nome=None, email=None, cpf=None,
                            data_nascimento=None, celular=None, endereco=None, foto=None,
                            senha=None, site_exibicao=None) -> bool:
        campos, valores = [], []
        for coluna, valor, obrigatorio in (
                ('nome', nome, True), ('email', email, True), ('cpf', cpf, False),
                ('data_nascimento', data_nascimento, False), ('celular', celular, False),
                ('endereco', endereco, False), ('foto', foto, False),
                ('site_exibicao', site_exibicao, True)):
            if valor is None or (obrigatorio and not _nulo(valor)):
                continue
            if coluna == 'email':
                valor = valor.strip().lower()
            campos.append(f'{coluna} = ?')
            valores.append(valor if obrigatorio else _nulo(valor))
        if _nulo(senha):
            campos.append('senha = ?')
            valores.append(self.hash_senha(senha))
        if not campos:
            return False
        try:
            return self.executar(f"UPDATE professores SET {', '.join(campos)} WHERE id = ?",
                                 tuple(valores) + (professor_id,)) > 0
        except ERROS_INTEGRIDADE:
            raise ErroNegocio('Email já cadastrado para outro professor')

    def listar_professores(self) -> List[Dict]:
        return self.consultar(f"SELECT {', '.join(_CAMPOS_PROFESSOR)} FROM professores ORDER BY nome")

    def obter_professor_por_id(self, professor_id: int) -> Optional[Dict]:
        return self.um(f"SELECT {', '.join(_CAMPOS_PROFESSOR)} FROM professores WHERE id = ?",
                       (professor_id,))

    def adicionar_disciplina_professor(self, professor_id: int, disciplina_id: int) -> bool:
        try:
            self.executar('INSERT INTO professor_disciplina (professor_id, disciplina_id) VALUES (?, ?)',
                          (professor_id, disciplina_id))
            return True
        except ERROS_INTEGRIDADE:
            return False

    def adicionar_serie_professor(self, professor_id: int, serie_id: int) -> bool:
        try:
            self.executar('INSERT INTO professor_serie (professor_id, serie_id) VALUES (?, ?)',
                          (professor_id, serie_id))
            return True
        except ERROS_INTEGRIDADE:
            return False

    def remover_serie_professor(self, professor_id: int, serie_id: int) -> bool:
        with self.transacao() as t:
            t.executar('DELETE FROM professor_disciplina_serie WHERE professor_id = ? AND serie_id = ?',
                       (professor_id, serie_id))
            return t.executar('DELETE FROM professor_serie WHERE professor_id = ? AND serie_id = ?',
                              (professor_id, serie_id)) > 0

    def obter_disciplinas_professor(self, professor_id: int) -> List[Dict]:
        return self.consultar(
            '''SELECT d.id, d.nome FROM disciplinas d
               JOIN professor_disciplina pd ON d.id = pd.disciplina_id
               WHERE pd.professor_id = ? ORDER BY d.nome''', (professor_id,))

    def obter_series_professor(self, professor_id: int, somente_abertas: bool = False) -> List[Dict]:
        sql = '''SELECT s.id, s.nome, s.ano, s.ano_letivo_id, s.nivel_id, s.turno FROM series s
                 JOIN professor_serie ps ON s.id = ps.serie_id
                 LEFT JOIN anos_letivos al ON al.id = s.ano_letivo_id
                 WHERE ps.professor_id = ?'''
        if somente_abertas:
            sql += " AND (al.status IS NULL OR al.status != 'encerrado')"
        return self.consultar(sql + ' ORDER BY s.ano DESC, s.nome', (professor_id,))

    def adicionar_disciplina_professor_serie(self, professor_id: int, disciplina_id: int,
                                             serie_id: int) -> bool:
        try:
            self.executar('''INSERT INTO professor_disciplina_serie (professor_id, disciplina_id, serie_id)
                             VALUES (?, ?, ?)''', (professor_id, disciplina_id, serie_id))
            return True
        except ERROS_INTEGRIDADE:
            return False

    def obter_disciplinas_professor_serie(self, professor_id: int, serie_id: int) -> List[Dict]:
        return self.consultar(
            '''SELECT d.id, d.nome FROM disciplinas d
               JOIN professor_disciplina_serie pds ON d.id = pds.disciplina_id
               WHERE pds.professor_id = ? AND pds.serie_id = ? ORDER BY d.nome''',
            (professor_id, serie_id))

    def remover_disciplina_professor_serie(self, professor_id: int, disciplina_id: int,
                                           serie_id: int) -> bool:
        return self.executar(
            '''DELETE FROM professor_disciplina_serie
               WHERE professor_id = ? AND disciplina_id = ? AND serie_id = ?''',
            (professor_id, disciplina_id, serie_id)) > 0

    def disciplinas_permitidas_professor(self, professor_id: int, serie_id: int) -> List[str]:
        """Nomes das disciplinas que o professor pode lançar na turma."""
        disciplinas = self.obter_disciplinas_professor_serie(professor_id, serie_id)
        if not disciplinas:
            disciplinas = self.obter_disciplinas_professor(professor_id)
        return [d['nome'] for d in disciplinas]

    def verificar_login_professor_com_turmas(self, email: str, senha: str) -> Optional[Dict]:
        professor = self.um('SELECT id, nome, senha FROM professores WHERE email = ?',
                            (email.strip().lower(),))
        if not professor or not self.verificar_senha(senha, professor['senha']):
            return None
        return {'id': professor['id'], 'nome': professor['nome'],
                'turmas': self.obter_series_professor(professor['id'], somente_abertas=True)}

    def professor_pode_acessar_turma(self, professor_id: int, serie_id: int) -> bool:
        return self.um('SELECT 1 AS ok FROM professor_serie WHERE professor_id = ? AND serie_id = ?',
                       (professor_id, serie_id)) is not None

    def aluno_pode_acessar_turma(self, aluno_id: int, serie_id: int) -> bool:
        return self.um('SELECT 1 AS ok FROM alunos WHERE id = ? AND serie_id = ?',
                       (aluno_id, serie_id)) is not None

    # ===== SÉRIES =====

    # ===== TURMAS (tabela "series": um nível dentro de um ano letivo) =====

    _SQL_TURMA = '''SELECT s.*, n.nome AS nivel_nome, al.status AS ano_letivo_status,
                           (SELECT COUNT(*) FROM matriculas m WHERE m.serie_id = s.id
                             AND m.status = 'cursando') AS ocupacao
                    FROM series s LEFT JOIN niveis n ON n.id = s.nivel_id
                    LEFT JOIN anos_letivos al ON al.id = s.ano_letivo_id'''

    def _validar_dados_turma(self, t: _Transacao, campos: Dict[str, Any]) -> Dict[str, Any]:
        if campos.get('nivel_id') and not t.um('SELECT id FROM niveis WHERE id = ?', (campos['nivel_id'],)):
            raise ErroNegocio('Nível não encontrado')
        if campos.get('turno') and campos['turno'] not in ('manha', 'tarde', 'integral'):
            raise ErroNegocio('Turno inválido (manha, tarde ou integral)')
        if 'vagas' in campos:
            campos['vagas'] = campos['vagas'] or None
            if campos['vagas'] is not None and campos['vagas'] < 1:
                raise ErroNegocio('O número de vagas deve ser maior que zero')
        return campos

    def adicionar_serie(self, nome: str, ano: Optional[int] = None, descricao: str = '',
                        ano_letivo_id: Optional[int] = None, nivel_id: Optional[int] = None,
                        turno: Optional[str] = None, sala: Optional[str] = None,
                        vagas: Optional[int] = None) -> int:
        with self.transacao() as t:
            if ano_letivo_id:
                letivo = t.um('SELECT * FROM anos_letivos WHERE id = ?', (ano_letivo_id,))
                if not letivo:
                    raise ErroNegocio('Ano letivo não encontrado')
                ano = letivo['ano']
            elif ano:
                ano_letivo_id = self._garantir_ano_letivo(t, ano)
            else:
                raise ErroNegocio('Informe o ano letivo da turma')
            if t.um('SELECT status FROM anos_letivos WHERE id = ?', (ano_letivo_id,))['status'] == 'encerrado':
                raise ErroNegocio('Não é possível criar turmas em um ano letivo encerrado')
            extras = self._validar_dados_turma(t, {'nivel_id': nivel_id, 'turno': _nulo(turno), 'vagas': vagas})
            return t.inserir(
                '''INSERT INTO series (nome, ano, descricao, ano_letivo_id, nivel_id, turno, sala, vagas)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                (nome, ano, descricao, ano_letivo_id, extras['nivel_id'], extras['turno'], _nulo(sala),
                 extras['vagas']))

    def listar_series(self, ano_letivo_id: Optional[int] = None) -> List[Dict]:
        sql, params = self._SQL_TURMA, ()
        if ano_letivo_id:
            sql += ' WHERE s.ano_letivo_id = ?'
            params = (ano_letivo_id,)
        return self.consultar(sql + ' ORDER BY s.ano DESC, n.ordem, s.nome', params)

    def obter_serie_por_id(self, serie_id: int) -> Optional[Dict]:
        return self.um(self._SQL_TURMA + ' WHERE s.id = ?', (serie_id,))

    def editar_serie(self, serie_id: int, **campos) -> bool:
        """Atualiza só os campos informados (nome, descricao, ano, ano_letivo_id, nivel_id, turno, sala, vagas)."""
        permitidos = ('nome', 'descricao', 'ano', 'ano_letivo_id', 'nivel_id', 'turno', 'sala', 'vagas')
        campos = {k: v for k, v in campos.items() if k in permitidos}
        if not campos:
            return False
        for chave in ('turno', 'sala', 'nivel_id'):
            if chave in campos:
                campos[chave] = _nulo(campos[chave])
        with self.transacao() as t:
            atual = t.um('SELECT * FROM series WHERE id = ?', (serie_id,))
            if not atual:
                return False
            campos = self._validar_dados_turma(t, campos)
            novo_ano_letivo = campos.pop('ano_letivo_id', None)
            novo_ano = campos.pop('ano', None)
            if novo_ano_letivo is None and novo_ano and novo_ano != atual['ano']:
                novo_ano_letivo = self._garantir_ano_letivo(t, novo_ano)
            if novo_ano_letivo and novo_ano_letivo != atual['ano_letivo_id']:
                if t.um('SELECT id FROM matriculas WHERE serie_id = ?', (serie_id,)):
                    raise ErroNegocio('A turma já tem matrículas: não é possível mudar o ano letivo')
                letivo = t.um('SELECT * FROM anos_letivos WHERE id = ?', (novo_ano_letivo,))
                if not letivo:
                    raise ErroNegocio('Ano letivo não encontrado')
                campos.update({'ano_letivo_id': letivo['id'], 'ano': letivo['ano']})
            if 'nivel_id' in campos:
                t.executar("UPDATE matriculas SET nivel_id = ? WHERE serie_id = ? AND status = 'cursando'",
                           (campos['nivel_id'], serie_id))
            sets = ', '.join(f'{c} = ?' for c in campos)
            return t.executar(f'UPDATE series SET {sets} WHERE id = ?', tuple(campos.values()) + (serie_id,)) > 0

    def excluir_serie(self, serie_id: int) -> bool:
        with self.transacao() as t:
            total = t.um('SELECT COUNT(*) AS total FROM alunos WHERE serie_id = ?', (serie_id,))['total']
            if total:
                raise ErroNegocio(f'A série possui {total} aluno(s) e não pode ser excluída')
            if t.um('SELECT id FROM matriculas WHERE serie_id = ?', (serie_id,)):
                raise ErroNegocio('A turma tem matrículas registradas (histórico) e não pode ser excluída')
            for tabela in ('professor_disciplina_serie', 'professor_serie', 'atividades'):
                t.executar(f'DELETE FROM {tabela} WHERE serie_id = ?', (serie_id,))
            return t.executar('DELETE FROM series WHERE id = ?', (serie_id,)) > 0

    # ===== SITE PÚBLICO (página Equipe e página Eventos) =====
    # Só saem daqui dados que podem ser públicos: primeiro nome, turma, matéria e função.

    _TITULOS = {'prof', 'prof.', 'profª', 'profª.', 'profa', 'profa.', 'professor', 'professora'}

    @classmethod
    def _primeiro_nome(cls, nome: str) -> str:
        """Primeiro nome, ignorando títulos como "Profª" digitados no cadastro."""
        partes = [p for p in (nome or '').split() if p.lower() not in cls._TITULOS]
        return partes[0] if partes else ''

    def equipe_publica(self) -> Dict[str, List[Dict[str, Any]]]:
        """Professores (por turma ou por matéria) e equipe de apoio, sem nenhum dado pessoal."""
        turmas = self.consultar(
            """SELECT p.id, s.nome FROM professores p
               JOIN professor_serie ps ON ps.professor_id = p.id
               JOIN series s ON s.id = ps.serie_id
               LEFT JOIN anos_letivos al ON al.id = s.ano_letivo_id
               LEFT JOIN niveis n ON n.id = s.nivel_id
               WHERE (al.status IS NULL OR al.status != 'encerrado')
               ORDER BY COALESCE(n.ordem, 999), s.nome""")
        materias = self.consultar(
            """SELECT pd.professor_id AS id, d.nome FROM professor_disciplina pd
               JOIN disciplinas d ON d.id = pd.disciplina_id
               UNION
               SELECT pds.professor_id AS id, d.nome FROM professor_disciplina_serie pds
               JOIN disciplinas d ON d.id = pds.disciplina_id
               ORDER BY nome""")
        por_id: Dict[str, Dict[int, List[str]]] = {'turma': {}, 'materia': {}}
        for chave, linhas in (('turma', turmas), ('materia', materias)):
            for linha in linhas:
                lista = por_id[chave].setdefault(linha['id'], [])
                if linha['nome'] not in lista:
                    lista.append(linha['nome'])
        resultado: Dict[str, List[Dict[str, Any]]] = {'professores': [], 'especialistas': [], 'apoio': []}
        for prof in self.consultar('SELECT id, nome, site_exibicao FROM professores ORDER BY nome'):
            modo = prof.get('site_exibicao') or 'turma'
            if modo == 'turma' and por_id['turma'].get(prof['id']):
                resultado['professores'].append({'_id': prof['id'], 'nome': self._primeiro_nome(prof['nome']),
                                                 'turmas': por_id['turma'][prof['id']]})
            elif modo == 'materia' and por_id['materia'].get(prof['id']):
                resultado['especialistas'].append({'nome': self._primeiro_nome(prof['nome']),
                                                   'materias': por_id['materia'][prof['id']]})
        # Professores na ordem das turmas (Infantil antes do 1º ano...), especialistas pela matéria
        ordem_turma = {prof_id: i for i, prof_id in enumerate(por_id['turma'])}
        resultado['professores'].sort(key=lambda p: ordem_turma[p.pop('_id')])
        resultado['especialistas'].sort(key=lambda p: (p['materias'][0], p['nome']))
        resultado['apoio'] = [{'nome': self._primeiro_nome(m['nome']), 'funcao': m['funcao']}
                              for m in self.listar_equipe_apoio()]
        return resultado

    def listar_equipe_apoio(self) -> List[Dict]:
        return self.consultar('SELECT id, nome, funcao FROM equipe_apoio ORDER BY funcao, nome')

    def adicionar_equipe_apoio(self, nome: str, funcao: str) -> int:
        with self.transacao() as t:
            return t.inserir('INSERT INTO equipe_apoio (nome, funcao) VALUES (?, ?)', (nome, funcao))

    def editar_equipe_apoio(self, membro_id: int, nome: str, funcao: str) -> bool:
        return self.executar('UPDATE equipe_apoio SET nome = ?, funcao = ? WHERE id = ?',
                             (nome, funcao, membro_id)) > 0

    def excluir_equipe_apoio(self, membro_id: int) -> bool:
        return self.executar('DELETE FROM equipe_apoio WHERE id = ?', (membro_id,)) > 0

    def listar_eventos(self, a_partir_de: Optional[str] = None) -> List[Dict]:
        """Eventos em ordem de data; com a_partir_de (AAAA-MM-DD), só os daquela data em diante."""
        if a_partir_de:
            return self.consultar('SELECT id, titulo, descricao, data, horario FROM eventos '
                                  'WHERE data >= ? ORDER BY data, id', (a_partir_de,))
        return self.consultar('SELECT id, titulo, descricao, data, horario FROM eventos ORDER BY data DESC, id')

    def adicionar_evento(self, titulo: str, data: str, descricao: str = '', horario: str = '') -> int:
        with self.transacao() as t:
            return t.inserir('INSERT INTO eventos (titulo, descricao, data, horario) VALUES (?, ?, ?, ?)',
                             (titulo, _nulo(descricao), data, _nulo(horario)))

    def editar_evento(self, evento_id: int, titulo: str, data: str, descricao: str = '',
                      horario: str = '') -> bool:
        return self.executar('UPDATE eventos SET titulo = ?, descricao = ?, data = ?, horario = ? WHERE id = ?',
                             (titulo, _nulo(descricao), data, _nulo(horario), evento_id)) > 0

    def excluir_evento(self, evento_id: int) -> bool:
        return self.executar('DELETE FROM eventos WHERE id = ?', (evento_id,)) > 0

    # ===== DISCIPLINAS =====

    def adicionar_disciplina(self, nome: str, descricao: str = '') -> int:
        try:
            with self.transacao() as t:
                return t.inserir('INSERT INTO disciplinas (nome, descricao) VALUES (?, ?)',
                                 (nome, descricao))
        except ERROS_INTEGRIDADE:
            raise ErroNegocio('Já existe uma disciplina com esse nome')

    def listar_disciplinas(self) -> List[Dict]:
        return self.consultar('SELECT * FROM disciplinas ORDER BY nome')

    def editar_disciplina(self, disciplina_id: int, nome=None, descricao=None) -> bool:
        campos, valores = [], []
        for coluna, valor in (('nome', nome), ('descricao', descricao)):
            if valor is not None:
                campos.append(f'{coluna} = ?')
                valores.append(valor)
        if not campos:
            return False
        try:
            return self.executar(f"UPDATE disciplinas SET {', '.join(campos)} WHERE id = ?",
                                 tuple(valores) + (disciplina_id,)) > 0
        except ERROS_INTEGRIDADE:
            raise ErroNegocio('Já existe uma disciplina com esse nome')

    def excluir_disciplina(self, disciplina_id: int) -> bool:
        with self.transacao() as t:
            for tabela in ('professor_disciplina_serie', 'professor_disciplina'):
                t.executar(f'DELETE FROM {tabela} WHERE disciplina_id = ?', (disciplina_id,))
            return t.executar('DELETE FROM disciplinas WHERE id = ?', (disciplina_id,)) > 0

    # ===== ALUNOS =====

    def gerar_matricula(self, t: Optional[_Transacao] = None) -> str:
        """Matrícula única no formato ABC12345/AAAA."""
        for _ in range(20):
            matricula = '{}{}/{}'.format(
                ''.join(random.choices(string.ascii_uppercase, k=3)),
                ''.join(random.choices(string.digits, k=5)),
                datetime.now().year)
            existe = (t.um if t else self.um)('SELECT id FROM alunos WHERE matricula = ?', (matricula,))
            if not existe:
                return matricula
        raise ErroNegocio('Não foi possível gerar uma matrícula única')

    def adicionar_aluno(self, nome: str, email: str, cpf: str, cpf_responsavel: str, endereco: str,
                        senha: str, serie_id: int, data_nascimento: str = '', responsavel: str = '',
                        telefone: str = '', foto: Optional[str] = None,
                        permitir_excedente: bool = False, naturalidade: str = '') -> Dict[str, Any]:
        """Cadastra o aluno e já o matricula na turma. Retorna {'id', 'matricula'}."""
        try:
            with self.transacao() as t:
                turma = t.um('SELECT * FROM series WHERE id = ?', (serie_id,))
                if not turma:
                    raise ErroNegocio('Série não encontrada')
                matricula = self.gerar_matricula(t)
                aluno_id = t.inserir(
                    '''INSERT INTO alunos (nome, email, matricula, cpf, cpf_responsavel, endereco, senha,
                                           serie_id, data_nascimento, responsavel, telefone, foto, situacao,
                                           naturalidade)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ativo', ?)''',
                    (nome, _nulo(email) and email.lower(), matricula, _nulo(cpf), _nulo(cpf_responsavel),
                     _nulo(endereco), self.hash_senha(senha), serie_id, _nulo(data_nascimento),
                     _nulo(responsavel), _nulo(telefone), foto, _nulo(naturalidade)))
                self._criar_matricula(t, aluno_id, turma, 'matricula', permitir_excedente)
                if _nulo(responsavel):
                    self._vincular_responsavel(t, aluno_id, {'nome': responsavel, 'cpf': cpf_responsavel,
                                                             'telefone': telefone},
                                               'responsavel_legal', True, True, sincronizar=False)
            return {'id': aluno_id, 'matricula': matricula}
        except ERROS_INTEGRIDADE:
            raise ErroNegocio('CPF já cadastrado para outro aluno')

    def atualizar_aluno(self, aluno_id: int, nome=None, email=None, cpf=None, cpf_responsavel=None,
                        endereco=None, serie_id=None, data_nascimento=None, responsavel=None,
                        telefone=None, senha=None, foto=None, permitir_excedente: bool = False,
                        naturalidade=None) -> bool:
        campos, valores = [], []
        for coluna, valor, obrigatorio in (
                ('nome', nome, True), ('email', email, False), ('cpf', cpf, True),
                ('cpf_responsavel', cpf_responsavel, False), ('endereco', endereco, False),
                ('data_nascimento', data_nascimento, False), ('responsavel', responsavel, False),
                ('telefone', telefone, False), ('foto', foto, True), ('naturalidade', naturalidade, False)):
            if valor is None or (obrigatorio and not _nulo(valor)):
                continue
            campos.append(f'{coluna} = ?')
            valores.append(_nulo(valor))
        if serie_id not in (None, ''):
            campos.append('serie_id = ?')
            valores.append(int(serie_id))
        if _nulo(senha):
            campos.append('senha = ?')
            valores.append(self.hash_senha(senha))
        if not campos:
            return False
        try:
            with self.transacao() as t:
                if serie_id not in (None, ''):
                    turma = t.um('SELECT * FROM series WHERE id = ?', (int(serie_id),))
                    if not turma:
                        raise ErroNegocio('Série não encontrada')
                    self._mudar_turma_matricula(t, aluno_id, turma, permitir_excedente)
                result = t.executar(f"UPDATE alunos SET {', '.join(campos)} WHERE id = ?",
                                    tuple(valores) + (aluno_id,)) > 0
                if responsavel is not None or cpf_responsavel is not None or telefone is not None:
                    self._atualizar_principal_pelo_legado(t, aluno_id)
                return result
        except ERROS_INTEGRIDADE:
            raise ErroNegocio('CPF já cadastrado para outro aluno')

    def _login_aluno(self, campo: str, valor: str, senha: str) -> Optional[Dict]:
        aluno = self.um(
            f'''SELECT a.id, a.nome, a.matricula, a.serie_id, a.situacao, s.nome AS serie_nome, s.ano, a.senha
                FROM alunos a JOIN series s ON a.serie_id = s.id WHERE a.{campo} = ?''', (valor,))
        if not aluno or aluno['situacao'] != 'ativo' or not self.verificar_senha(senha, aluno['senha']):
            return None
        aluno.pop('senha')
        return aluno

    def verificar_login_aluno(self, email: str, senha: str) -> Optional[Dict]:
        return self._login_aluno('email', email.strip().lower(), senha)

    def verificar_login_aluno_por_matricula(self, matricula: str, senha: str) -> Optional[Dict]:
        return self._login_aluno('matricula', matricula.strip().upper(), senha)

    def listar_alunos(self, serie_id: Optional[int] = None, series_ids: Optional[List[int]] = None,
                      situacao: Optional[str] = 'ativo') -> List[Dict]:
        """situacao: 'ativo' (padrão), outra situação (egresso, transferido…) ou None para todas."""
        sql = (f"SELECT {', '.join(_CAMPOS_ALUNO)}, s.nome AS serie_nome "
               'FROM alunos a LEFT JOIN series s ON a.serie_id = s.id')
        condicoes, params = [], []
        if serie_id is not None:
            condicoes.append('a.serie_id = ?')
            params.append(serie_id)
        elif series_ids is not None:
            if not series_ids:
                return []
            condicoes.append('a.serie_id IN ({})'.format(','.join('?' * len(series_ids))))
            params.extend(series_ids)
        if situacao:
            condicoes.append('a.situacao = ?')
            params.append(situacao)
        if condicoes:
            sql += ' WHERE ' + ' AND '.join(condicoes)
        return self.consultar(sql + ' ORDER BY a.nome', tuple(params))

    def obter_aluno_por_foto(self, foto: str) -> Optional[Dict]:
        return self.um('SELECT id, serie_id FROM alunos WHERE foto = ?', (foto,))

    def obter_aluno_por_id(self, aluno_id: int) -> Optional[Dict]:
        return self.um(
            f"SELECT {', '.join(_CAMPOS_ALUNO)}, s.nome AS serie_nome "
            'FROM alunos a LEFT JOIN series s ON a.serie_id = s.id WHERE a.id = ?', (aluno_id,))

    # ===== FREQUÊNCIA =====

    def registrar_frequencia(self, aluno_id: int, data: str, presente: bool,
                             observacao: str = '') -> int:
        with self.transacao() as t:
            existente = t.um('SELECT id FROM frequencia WHERE aluno_id = ? AND data = ?', (aluno_id, data))
            if existente:
                t.executar('UPDATE frequencia SET presente = ?, observacao = ? WHERE id = ?',
                           (bool(presente), observacao, existente['id']))
                return existente['id']
            return t.inserir('INSERT INTO frequencia (aluno_id, data, presente, observacao) '
                             'VALUES (?, ?, ?, ?)', (aluno_id, data, bool(presente), observacao))

    def obter_frequencia_aluno(self, aluno_id: int, data_inicio: Optional[str] = None,
                               data_fim: Optional[str] = None) -> List[Dict]:
        if data_inicio and data_fim:
            return self.consultar('SELECT * FROM frequencia WHERE aluno_id = ? AND data BETWEEN ? AND ? '
                                  'ORDER BY data DESC', (aluno_id, data_inicio, data_fim))
        return self.consultar('SELECT * FROM frequencia WHERE aluno_id = ? ORDER BY data DESC', (aluno_id,))

    def listar_frequencia(self, serie_id: Optional[int] = None) -> List[Dict]:
        """Com serie_id, traz as presenças dos alunos matriculados na turma dentro do ano letivo dela."""
        if serie_id is None:
            return self.consultar('SELECT * FROM frequencia ORDER BY data DESC')
        turma = self.obter_serie_por_id(serie_id)
        letivo = self.obter_ano_letivo(turma['ano_letivo_id']) if turma and turma['ano_letivo_id'] else None
        if not letivo:
            return self.consultar('SELECT f.* FROM frequencia f JOIN alunos a ON f.aluno_id = a.id '
                                  'WHERE a.serie_id = ? ORDER BY f.data DESC', (serie_id,))
        inicio, fim = self.intervalo_ano_letivo(letivo)
        return self.consultar(
            '''SELECT f.* FROM frequencia f JOIN matriculas m ON m.aluno_id = f.aluno_id AND m.serie_id = ?
               WHERE f.data BETWEEN ? AND ? ORDER BY f.data DESC''', (serie_id, inicio, fim))

    # ===== NOTAS =====

    @staticmethod
    def calcular_media_bimestral(avm, avb, rec):
        """MB = média de AVM e AVB; se < 6 e houver REC, usa a maior das duas com REC."""
        if avm is None or avb is None:
            return None, False
        mb = (avm + avb) / 2
        if mb < 6 and rec is not None:
            return (max(avm, avb) + rec) / 2, True
        return mb, False

    def registrar_nota(self, aluno_id: int, professor_id: int, disciplina: str, nota: Optional[float],
                       bimestre: int, observacao: str = '', avm: Optional[float] = None,
                       avb: Optional[float] = None, rec: Optional[float] = None,
                       ano_letivo_id: Optional[int] = None) -> int:
        """Grava a nota no ano letivo da turma do aluno; se já houver lançamento do aluno na
        disciplina/bimestre/ano, atualiza."""
        mb, usou_rec = self.calcular_media_bimestral(avm, avb, rec)
        if usou_rec:
            observacao = f'{observacao} [REC ativada]'.strip()
        if nota is None:
            nota = mb
        with self.transacao() as t:
            if ano_letivo_id is None:
                turma = t.um('SELECT s.ano_letivo_id FROM alunos a JOIN series s ON s.id = a.serie_id '
                             'WHERE a.id = ?', (aluno_id,))
                ano_letivo_id = turma['ano_letivo_id'] if turma else None
            catalogo = t.um('SELECT id FROM disciplinas WHERE nome = ?', (disciplina,))
            disciplina_id = catalogo['id'] if catalogo else None
            existente = t.um('SELECT id FROM notas WHERE aluno_id = ? AND disciplina = ? AND bimestre = ? '
                             'AND (ano_letivo_id = ? OR ano_letivo_id IS NULL) ORDER BY id DESC',
                             (aluno_id, disciplina, bimestre, ano_letivo_id))
            if existente:
                t.executar('''UPDATE notas SET professor_id = ?, nota = ?, observacao = ?, avm = ?,
                              avb = ?, rec = ?, mb = ?, ano_letivo_id = ?, disciplina_id = ? WHERE id = ?''',
                           (professor_id, nota, observacao, avm, avb, rec, mb, ano_letivo_id,
                            disciplina_id, existente['id']))
                return existente['id']
            return t.inserir(
                '''INSERT INTO notas (aluno_id, professor_id, disciplina, nota, bimestre, observacao,
                                      avm, avb, rec, mb, ano_letivo_id, disciplina_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (aluno_id, professor_id, disciplina, nota, bimestre, observacao, avm, avb, rec, mb,
                 ano_letivo_id, disciplina_id))

    def obter_notas_aluno(self, aluno_id: int, bimestre: Optional[int] = None,
                          ano_letivo_id: Optional[int] = None) -> List[Dict]:
        sql = ('SELECT n.*, p.nome AS professor_nome FROM notas n '
               'LEFT JOIN professores p ON n.professor_id = p.id WHERE n.aluno_id = ?')
        params: tuple = (aluno_id,)
        if bimestre:
            sql += ' AND n.bimestre = ?'
            params += (bimestre,)
        if ano_letivo_id:
            sql += ' AND n.ano_letivo_id = ?'
            params += (ano_letivo_id,)
        return self.consultar(sql + ' ORDER BY n.bimestre, n.disciplina', params)

    def listar_notas(self, serie_id: Optional[int] = None,
                     disciplinas: Optional[List[str]] = None) -> List[Dict]:
        """Com serie_id, traz só as notas do ano letivo da turma (não mistura anos anteriores)."""
        sql = 'SELECT n.* FROM notas n JOIN alunos a ON n.aluno_id = a.id'
        condicoes, params = [], []
        if serie_id is not None:
            sql += ' JOIN series s ON s.id = a.serie_id'
            condicoes.append('a.serie_id = ?')
            condicoes.append('(n.ano_letivo_id = s.ano_letivo_id OR n.ano_letivo_id IS NULL)')
            params.append(serie_id)
        if disciplinas is not None:
            if not disciplinas:
                return []
            condicoes.append('n.disciplina IN ({})'.format(','.join('?' * len(disciplinas))))
            params.extend(disciplinas)
        if condicoes:
            sql += ' WHERE ' + ' AND '.join(condicoes)
        return self.consultar(sql + ' ORDER BY n.bimestre, n.disciplina, a.nome', tuple(params))

    # ===== ATIVIDADES =====

    def criar_atividade(self, serie_id: int, professor_id: int, titulo: str, descricao: str = '',
                        data_criacao: Optional[str] = None, data_entrega: Optional[str] = None,
                        hora_inicio: Optional[str] = None, hora_fim: Optional[str] = None,
                        tipo: Optional[str] = None) -> int:
        with self.transacao() as t:
            return t.inserir(
                '''INSERT INTO atividades (serie_id, professor_id, titulo, descricao, data_criacao,
                                           data_entrega, status, hora_inicio, hora_fim, tipo)
                   VALUES (?, ?, ?, ?, ?, ?, 'ativa', ?, ?, ?)''',
                (serie_id, professor_id, titulo, descricao,
                 _nulo(data_criacao) or datetime.now().strftime('%Y-%m-%d'), _nulo(data_entrega),
                 _nulo(hora_inicio), _nulo(hora_fim), _nulo(tipo)))

    def obter_atividade_por_id(self, atividade_id: int) -> Optional[Dict]:
        return self.um('SELECT * FROM atividades WHERE id = ?', (atividade_id,))

    def obter_atividades_turma(self, serie_id: int) -> List[Dict]:
        return self.consultar(
            '''SELECT a.*, p.nome AS professor_nome FROM atividades a
               LEFT JOIN professores p ON a.professor_id = p.id
               WHERE a.serie_id = ? AND a.status = 'ativa' ORDER BY a.data_criacao DESC''', (serie_id,))

    def atualizar_atividade(self, atividade_id: int, titulo=None, descricao=None, data_criacao=None,
                            data_entrega=None, status=None, hora_inicio=None, hora_fim=None,
                            tipo=None) -> bool:
        campos, valores = [], []
        for coluna, valor in (('titulo', titulo), ('descricao', descricao), ('data_criacao', data_criacao),
                              ('data_entrega', data_entrega), ('status', status),
                              ('hora_inicio', hora_inicio), ('hora_fim', hora_fim), ('tipo', tipo)):
            if valor is not None:
                campos.append(f'{coluna} = ?')
                valores.append(_nulo(valor) if coluna.startswith(('data_', 'hora_')) else valor)
        if not campos:
            return False
        return self.executar(f"UPDATE atividades SET {', '.join(campos)} WHERE id = ?",
                             tuple(valores) + (atividade_id,)) > 0

    def excluir_atividade(self, atividade_id: int) -> bool:
        return self.executar('DELETE FROM atividades WHERE id = ?', (atividade_id,)) > 0

    # ===== ARQUIVO MORTO =====

    def _ajustar_sequencia(self, t: _Transacao, tabela: str):
        """No PostgreSQL, ids inseridos manualmente não avançam a sequência."""
        if self.usar_postgresql:
            t.executar(f"SELECT setval(pg_get_serial_sequence('{tabela}', 'id'), "
                       f"COALESCE((SELECT MAX(id) FROM {tabela}), 1))")

    def _inserir_morto(self, t: _Transacao, tabela: str, dados: Dict[str, Any], coluna_original: str):
        """Insere no arquivo morto, aceitando o formato antigo (id = id original) e o
        formato criado em versões intermediárias (id próprio + coluna <entidade>_id)."""
        colunas = self._colunas(t, tabela)
        if coluna_original in colunas:
            dados = dict(dados)
            dados[coluna_original] = dados.pop('id')
        dados = {k: v for k, v in dados.items() if k in colunas}
        t.executar(f"INSERT INTO {tabela} ({', '.join(dados)}) VALUES ({', '.join('?' * len(dados))})",
                   tuple(dados.values()))

    def _buscar_morto(self, t: _Transacao, tabela: str, coluna_original: str, registro_id: int):
        coluna = coluna_original if coluna_original in self._colunas(t, tabela) else 'id'
        registro = t.um(f'SELECT * FROM {tabela} WHERE {coluna} = ?', (registro_id,))
        if registro:
            registro['id'] = registro_id
        return registro, coluna

    def excluir_professor(self, professor_id: int, motivo: str = '') -> bool:
        try:
            with self.transacao() as t:
                prof = t.um('SELECT * FROM professores WHERE id = ?', (professor_id,))
                if not prof:
                    return False
                dados = {k: prof[k] for k in ('id', 'nome', 'email', 'senha', 'cpf', 'data_nascimento',
                                              'celular', 'endereco', 'foto', 'data_cadastro')}
                dados['motivo_exclusao'] = motivo
                self._inserir_morto(t, 'professores_mortos', dados, 'professor_id')
                for tabela in ('professor_disciplina_serie', 'professor_disciplina', 'professor_serie'):
                    t.executar(f'DELETE FROM {tabela} WHERE professor_id = ?', (professor_id,))
                t.executar('DELETE FROM professores WHERE id = ?', (professor_id,))
                return True
        except ERROS_INTEGRIDADE:
            raise ErroNegocio('O professor possui notas ou atividades registradas e não pode ser excluído')

    def excluir_aluno(self, aluno_id: int, motivo: str = '') -> bool:
        with self.transacao() as t:
            aluno = t.um('SELECT * FROM alunos WHERE id = ?', (aluno_id,))
            if not aluno:
                return False
            dados = {k: aluno[k] for k in ('id', 'nome', 'email', 'matricula', 'cpf', 'cpf_responsavel',
                                           'endereco', 'senha', 'serie_id', 'data_nascimento',
                                           'responsavel', 'telefone', 'foto', 'situacao', 'naturalidade',
                                           'data_cadastro')}
            dados['motivo_exclusao'] = motivo
            self._inserir_morto(t, 'alunos_mortos', dados, 'aluno_id')
            t.executar("UPDATE matriculas SET status = 'arquivado' WHERE aluno_id = ? AND status = 'cursando'",
                       (aluno_id,))
            for freq in t.consultar('SELECT * FROM frequencia WHERE aluno_id = ?', (aluno_id,)):
                self._inserir_morto(t, 'frequencia_morta', freq, 'frequencia_id')
            for nota in t.consultar('SELECT * FROM notas WHERE aluno_id = ?', (aluno_id,)):
                self._inserir_morto(t, 'notas_mortas', nota, 'nota_id')
            t.executar('DELETE FROM frequencia WHERE aluno_id = ?', (aluno_id,))
            t.executar('DELETE FROM notas WHERE aluno_id = ?', (aluno_id,))
            t.executar('DELETE FROM alunos WHERE id = ?', (aluno_id,))
            return True

    def restaurar_professor(self, professor_id: int) -> bool:
        try:
            with self.transacao() as t:
                prof, coluna = self._buscar_morto(t, 'professores_mortos', 'professor_id', professor_id)
                if not prof:
                    return False
                if not prof.get('senha'):
                    raise ErroNegocio('Registro antigo sem senha: cadastre o professor novamente')
                t.executar(
                    '''INSERT INTO professores (id, nome, email, senha, cpf, data_nascimento, celular,
                                                endereco, foto, data_cadastro)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                    (professor_id, prof['nome'], prof['email'], prof['senha'], prof['cpf'],
                     prof['data_nascimento'], prof['celular'], prof['endereco'], prof['foto'],
                     prof['data_cadastro']))
                t.executar(f'DELETE FROM professores_mortos WHERE {coluna} = ?', (professor_id,))
                self._ajustar_sequencia(t, 'professores')
                return True
        except ERROS_INTEGRIDADE:
            raise ErroNegocio('Não foi possível restaurar: email ou ID já em uso')

    def restaurar_aluno(self, aluno_id: int) -> bool:
        try:
            with self.transacao() as t:
                aluno, coluna = self._buscar_morto(t, 'alunos_mortos', 'aluno_id', aluno_id)
                if not aluno:
                    return False
                if not t.um('SELECT id FROM series WHERE id = ?', (aluno['serie_id'],)):
                    raise ErroNegocio('A série do aluno não existe mais: recrie a série antes de restaurar')
                t.executar(
                    '''INSERT INTO alunos (id, nome, email, matricula, cpf, cpf_responsavel, endereco, senha,
                                           serie_id, data_nascimento, responsavel, telefone, foto,
                                           situacao, data_cadastro, naturalidade)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                    (aluno_id, aluno['nome'], aluno['email'], aluno['matricula'], aluno['cpf'],
                     aluno['cpf_responsavel'], aluno['endereco'], aluno['senha'], aluno['serie_id'],
                     aluno['data_nascimento'], aluno['responsavel'], aluno['telefone'], aluno['foto'],
                     aluno.get('situacao') or 'ativo', aluno['data_cadastro'], aluno.get('naturalidade')))
                self._ajustar_sequencia(t, 'alunos')
                t.executar("UPDATE matriculas SET status = 'cursando' WHERE aluno_id = ? AND status = 'arquivado'",
                           (aluno_id,))
                for freq in t.consultar('SELECT * FROM frequencia_morta WHERE aluno_id = ?', (aluno_id,)):
                    t.executar('INSERT INTO frequencia (aluno_id, data, presente, observacao, data_registro) '
                               'VALUES (?, ?, ?, ?, ?)',
                               (aluno_id, freq['data'], freq['presente'], freq['observacao'],
                                freq['data_registro']))
                for n in t.consultar('SELECT * FROM notas_mortas WHERE aluno_id = ?', (aluno_id,)):
                    t.executar(
                        '''INSERT INTO notas (aluno_id, professor_id, disciplina, nota, bimestre,
                                              data_registro, observacao, avm, avb, rec, mb,
                                              ano_letivo_id, disciplina_id)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                        (aluno_id, n['professor_id'], n['disciplina'], n['nota'], n['bimestre'],
                         n['data_registro'], n['observacao'], n.get('avm'), n.get('avb'),
                         n.get('rec'), n.get('mb'), n.get('ano_letivo_id'), n.get('disciplina_id')))
                t.executar('DELETE FROM frequencia_morta WHERE aluno_id = ?', (aluno_id,))
                t.executar('DELETE FROM notas_mortas WHERE aluno_id = ?', (aluno_id,))
                t.executar(f'DELETE FROM alunos_mortos WHERE {coluna} = ?', (aluno_id,))
                return True
        except ERROS_INTEGRIDADE:
            raise ErroNegocio('Não foi possível restaurar: CPF, matrícula ou ID já em uso')

    def listar_arquivo_morto(self) -> Dict[str, List[Dict]]:
        resultado = {}
        with self.transacao() as t:
            for chave, tabela, coluna in (('professores', 'professores_mortos', 'professor_id'),
                                          ('alunos', 'alunos_mortos', 'aluno_id')):
                tem_original = coluna in self._colunas(t, tabela)
                registros = t.consultar(f'SELECT * FROM {tabela} ORDER BY data_exclusao DESC')
                for r in registros:
                    r.pop('senha', None)
                    if tem_original:
                        r['id'] = r[coluna]
                resultado[chave] = registros
        return resultado

    # ===== ARQUIVOS (fotos) =====

    def salvar_arquivo(self, nome: str, tipo: str, conteudo: bytes):
        blob = psycopg2.Binary(conteudo) if self.usar_postgresql else sqlite3.Binary(conteudo)
        self.executar('INSERT INTO arquivos (nome, tipo, conteudo) VALUES (?, ?, ?)', (nome, tipo, blob))

    def obter_arquivo(self, nome: str) -> Optional[Dict[str, Any]]:
        with self.transacao() as t:
            t._cursor.execute(self._sql('SELECT tipo, conteudo FROM arquivos WHERE nome = ?'), (nome,))
            registro = t._cursor.fetchone()
        if not registro:
            return None
        return {'tipo': registro['tipo'], 'conteudo': bytes(registro['conteudo'])}

    def excluir_arquivo(self, nome: str):
        self.executar('DELETE FROM arquivos WHERE nome = ?', (nome,))

    # ===== EXPORTAÇÃO (cópia de segurança) =====

    # Tabelas fora da exportação: controle de sessão/login e os binários das fotos
    _TABELAS_SEM_EXPORTACAO = {'tokens_revogados', 'login_tentativas', 'arquivos'}

    def listar_tabelas(self) -> List[str]:
        if self.usar_postgresql:
            linhas = self.consultar("SELECT table_name AS nome FROM information_schema.tables "
                                    "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE' "
                                    "ORDER BY table_name")
        else:
            linhas = self.consultar("SELECT name AS nome FROM sqlite_master WHERE type = 'table' "
                                    "AND name NOT LIKE 'sqlite_%' ORDER BY name")
        return [r['nome'] for r in linhas]

    def exportar_dados(self) -> Dict[str, List[Dict[str, Any]]]:
        """Cópia de todos os registros, sem hashes de senha, para guardar fora do servidor."""
        dados = {}
        with self.transacao() as t:
            for tabela in self.listar_tabelas():
                if tabela in self._TABELAS_SEM_EXPORTACAO or not re.match(r'^[a-z_][a-z0-9_]*$', tabela):
                    continue
                registros = t.consultar(f'SELECT * FROM {tabela}')
                for r in registros:
                    r.pop('senha', None)
                dados[tabela] = registros
        return dados

    # ===== ESTATÍSTICAS =====

    def obter_estatisticas(self) -> Dict[str, int]:
        with self.transacao() as t:
            return {
                f'total_{nome}': t.um(f'SELECT COUNT(*) AS total FROM {nome}')['total']
                for nome in ('professores', 'series', 'alunos', 'disciplinas')
            }


def validar_senha(senha: str, minimo: int) -> Optional[str]:
    """Retorna a mensagem de erro, ou None se a senha é aceitável."""
    if not senha or len(senha) < minimo:
        return f'A senha deve ter pelo menos {minimo} caracteres'
    return None


def inicializar_banco() -> BancoDados:
    db = BancoDados()
    stats = db.obter_estatisticas()
    print('Estatísticas do banco de dados:')
    for chave, valor in stats.items():
        print(f'   {chave}: {valor}')
    return db


if __name__ == '__main__':
    inicializar_banco()
