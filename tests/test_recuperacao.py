"""Recuperação de senha por código (email/SMS) e redefinição do administrador pelo ambiente."""
import re
from unittest import mock

import config
import envio
from tests.test_api import BaseApi, SENHA


class TestRecuperacaoSenha(BaseApi):
    def setUp(self):
        self.enviados = []
        self.patches = [
            mock.patch.object(config, 'SMTP_HOST', 'smtp.teste'),
            mock.patch.object(config, 'SMTP_REMETENTE', 'escola@teste.com'),
            mock.patch.object(config, 'TWILIO_ACCOUNT_SID', 'AC1'),
            mock.patch.object(config, 'TWILIO_AUTH_TOKEN', 'tok'),
            mock.patch.object(config, 'TWILIO_NUMERO', '+15550001111'),
            mock.patch.object(envio, 'enviar_email', lambda d, a, t: self.enviados.append(('email', d, t))),
            mock.patch.object(envio, 'enviar_sms', lambda n, t: self.enviados.append(('celular', n, t))),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def _criar_usuario(self, email, celular=''):
        r = self.req('POST', '/api/usuarios', self.admin, nome='Rec', email=email, senha=SENHA,
                     papel='secretaria', celular=celular)
        self.assertEqual(r.status_code, 201, r.get_json())

    def _codigo(self):
        return re.search(r'\b(\d{6})\b', self.enviados[-1][2]).group(1)

    def test_canais(self):
        self.assertEqual(self.c.get('/api/recuperar-senha/canais').get_json(), {'email': True, 'celular': True})

    def test_recuperar_por_email(self):
        self._criar_usuario('rec1@teste.com')
        r = self.c.post('/api/recuperar-senha/solicitar',
                        json={'tipo_usuario': 'secretaria', 'email': 'rec1@teste.com', 'canal': 'email'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.enviados[-1][:2], ('email', 'rec1@teste.com'))
        r = self.c.post('/api/recuperar-senha/confirmar',
                        json={'tipo_usuario': 'secretaria', 'email': 'rec1@teste.com',
                              'codigo': self._codigo(), 'nova_senha': 'NovaSenha#1'})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.logar('secretaria', email='rec1@teste.com', senha='NovaSenha#1')
        # o código só vale uma vez
        r = self.c.post('/api/recuperar-senha/confirmar',
                        json={'tipo_usuario': 'secretaria', 'email': 'rec1@teste.com',
                              'codigo': self._codigo(), 'nova_senha': 'OutraSenha#2'})
        self.assertEqual(r.status_code, 400)

    def test_recuperar_por_celular(self):
        self._criar_usuario('rec2@teste.com', celular='(82) 99385-0000')
        r = self.c.post('/api/recuperar-senha/solicitar',
                        json={'tipo_usuario': 'administrador', 'email': 'rec2@teste.com', 'canal': 'celular'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.enviados[-1][0], 'celular')
        self.assertEqual(envio.celular_e164(self.enviados[-1][1]), '+5582993850000')

    def test_conta_inexistente_tem_mesma_resposta(self):
        r = self.c.post('/api/recuperar-senha/solicitar',
                        json={'tipo_usuario': 'administrador', 'email': 'ninguem@teste.com', 'canal': 'email'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.enviados, [])

    def test_codigo_errado_invalida_apos_tentativas(self):
        self._criar_usuario('rec3@teste.com')
        self.c.post('/api/recuperar-senha/solicitar',
                    json={'tipo_usuario': 'secretaria', 'email': 'rec3@teste.com', 'canal': 'email'})
        certo = self._codigo()
        errado = '000000' if certo != '000000' else '111111'
        for _ in range(config.RECUPERACAO_MAX_TENTATIVAS):
            self.c.post('/api/recuperar-senha/confirmar',
                        json={'tipo_usuario': 'secretaria', 'email': 'rec3@teste.com',
                              'codigo': errado, 'nova_senha': 'NovaSenha#1'})
        r = self.c.post('/api/recuperar-senha/confirmar',
                        json={'tipo_usuario': 'secretaria', 'email': 'rec3@teste.com',
                              'codigo': certo, 'nova_senha': 'NovaSenha#1'})
        self.assertIn(r.status_code, (400, 429))

    def test_canal_nao_configurado(self):
        with mock.patch.object(config, 'TWILIO_ACCOUNT_SID', ''):
            r = self.c.post('/api/recuperar-senha/solicitar',
                            json={'tipo_usuario': 'secretaria', 'email': 'x@teste.com', 'canal': 'celular'})
        self.assertEqual(r.status_code, 503)

    def test_celular_invalido_no_cadastro(self):
        r = self.req('POST', '/api/usuarios', self.admin, nome='X', email='rec4@teste.com', senha=SENHA,
                     papel='secretaria', celular='123')
        self.assertEqual(r.status_code, 400)


class TestRedefinirAdministrador(BaseApi):
    def test_redefine_senha_e_reativa(self):
        from app import db
        self._criar = self.req('POST', '/api/usuarios', self.admin, nome='Adm2', email='adm2@teste.com',
                               senha=SENHA, papel='secretaria')
        db.redefinir_administrador('ADM2@teste.com', 'Recuperada#2026')
        r = self.c.post('/api/login', json={'tipo_usuario': 'administrador', 'email': 'adm2@teste.com',
                                            'senha': 'Recuperada#2026'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()['tipo'], 'administrador')

    def test_cria_quando_nao_existe(self):
        from app import db
        db.redefinir_administrador('novoadm@teste.com', 'Recuperada#2026')
        self.logar('administrador', email='novoadm@teste.com', senha='Recuperada#2026')


class TestCelular(BaseApi):
    def test_formatos(self):
        self.assertEqual(envio.celular_e164('(82) 99385-8882'), '+5582993858882')
        self.assertEqual(envio.celular_e164('+55 82 99385-8882'), '+5582993858882')
        self.assertEqual(envio.celular_e164('5582993858882'), '+5582993858882')
        self.assertEqual(envio.celular_e164('123'), '')
