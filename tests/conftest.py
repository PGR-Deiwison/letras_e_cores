"""Configura o ambiente de teste ANTES de qualquer import de config/app/banco_dados.

Sem isto, rodar `pytest` com os dois arquivos juntos fazia o config ser carregado com os
valores padrão (banco escola.db na pasta do projeto), e os testes da API falhavam.
"""
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix='letras_e_cores_testes_')
os.environ['DATABASE_NAME'] = os.path.join(_TMP, 'teste.db')
os.environ['FOTOS_DIR'] = os.path.join(_TMP, 'fotos')
os.environ['ADMIN_EMAIL'] = 'admin@teste.com'
os.environ['ADMIN_PASSWORD'] = 'SenhaAdmin#2026'
os.environ['FLASK_ENV'] = 'development'
os.environ['PRODUCTION'] = 'False'
os.environ.pop('RENDER', None)
# TEST_DATABASE_URL permite rodar a suíte contra PostgreSQL (usado no GitHub Actions)
if os.environ.get('TEST_DATABASE_URL'):
    os.environ['DATABASE_URL'] = os.environ['TEST_DATABASE_URL']
else:
    os.environ.pop('DATABASE_URL', None)
