import unittest
from datetime import date, timedelta

# O ambiente de teste (banco temporário, senha do admin) é definido em tests/conftest.py

from app import app, db  # noqa: E402

SENHA = 'Senha#12345'
FOTO_PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=='


_CTX = {}


class BaseApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = app.test_client()
        if not _CTX:  # cenário criado uma única vez e compartilhado entre as classes de teste
            _CTX.update(cls._montar_cenario())
        for chave, valor in _CTX.items():
            setattr(cls, chave, valor)

    @classmethod
    def _montar_cenario(cls):
        ctx = {}
        cls.admin = cls.logar('administrador', email='admin@teste.com', senha='SenhaAdmin#2026')
        ctx['admin'] = cls.admin

        r = cls.req('POST', '/api/usuarios', cls.admin, nome='Sec', email='sec@teste.com', senha=SENHA, papel='secretaria')
        assert r.status_code == 201, r.get_json()
        r = cls.req('POST', '/api/usuarios', cls.admin, nome='Coord', email='coord@teste.com', senha=SENHA, papel='coordenador')
        assert r.status_code == 201, r.get_json()
        ctx['sec'] = cls.sec = cls.logar('secretaria', email='sec@teste.com')
        ctx['coord'] = cls.coord = cls.logar('coordenador', email='coord@teste.com')

        niveis = {n['nome']: n['id'] for n in cls.req('GET', '/api/niveis', cls.sec).get_json()}
        ctx['niveis'] = niveis
        r = cls.req('POST', '/api/series', cls.sec, nome='1º Ano A', ano=2027, nivel_id=niveis['1º Ano'], turno='manha')
        assert r.status_code == 201, r.get_json()
        ctx['serie1'] = cls.serie1 = r.get_json()['id']
        ctx['serie2'] = cls.serie2 = cls.req('POST', '/api/series', cls.sec, nome='2º Ano A', ano=2027,
                                             nivel_id=niveis['2º Ano']).get_json()['id']
        ctx['mat'] = cls.mat = cls.req('POST', '/api/disciplinas', cls.sec, nome='Matemática').get_json()['id']
        ctx['por'] = cls.por = cls.req('POST', '/api/disciplinas', cls.sec, nome='Português').get_json()['id']

        r = cls.req('POST', '/api/professores', cls.sec, nome='Prof Ana', email='ana@teste.com', senha=SENHA,
                    disciplinas=[cls.mat], series=[cls.serie1])
        ctx['prof_id'] = cls.prof_id = r.get_json()['id']
        db.adicionar_disciplina_professor_serie(cls.prof_id, cls.mat, cls.serie1)
        ctx['prof'] = cls.logar('professor', email='ana@teste.com')

        r = cls.req('POST', '/api/professores', cls.sec, nome='Prof Beto', email='beto@teste.com', senha=SENHA,
                    disciplinas=[cls.por], series=[cls.serie2])
        ctx['prof2_id'] = r.get_json()['id']
        ctx['prof2'] = cls.logar('professor', email='beto@teste.com')

        r = cls.req('POST', '/api/alunos', cls.sec, nome='Aluno Um', cpf='11111111111', serie_id=cls.serie1,
                    senha='aluno123', foto=FOTO_PNG)
        assert r.status_code == 201, r.get_json()
        ctx['aluno_id'], ctx['matricula'] = r.get_json()['id'], r.get_json()['matricula']
        r = cls.req('POST', '/api/alunos', cls.sec, nome='Aluno Dois', cpf='22222222222', serie_id=cls.serie2,
                    senha='aluno123')
        ctx['aluno2_id'], ctx['matricula2'] = r.get_json()['id'], r.get_json()['matricula']
        ctx['aluno'] = cls.logar('aluno', matricula=ctx['matricula'], senha='aluno123')
        return ctx

    @classmethod
    def logar(cls, tipo, email=None, matricula=None, senha=SENHA):
        corpo = {'tipo_usuario': tipo, 'senha': senha}
        if email:
            corpo['email'] = email
        if matricula:
            corpo['matricula'] = matricula
        r = cls.c.post('/api/login', json=corpo)
        assert r.status_code == 200, r.get_json()
        return r.get_json()['access_token']

    @classmethod
    def req(cls, metodo, url, token=None, **corpo):
        cabecalhos = {'Authorization': f'Bearer {token}'} if token else {}
        return cls.c.open(url, method=metodo, json=corpo or None, headers=cabecalhos)


class TestAutenticacao(BaseApi):
    def test_login_retorna_papel_real(self):
        r = self.c.post('/api/login', json={'tipo_usuario': 'administrador', 'email': 'coord@teste.com', 'senha': SENHA})
        self.assertEqual(r.get_json()['tipo'], 'coordenador')

    def test_credenciais_invalidas_e_bloqueio(self):
        for _ in range(5):
            r = self.c.post('/api/login', json={'tipo_usuario': 'professor', 'email': 'ana@teste.com', 'senha': 'errada123'})
            self.assertEqual(r.status_code, 401)
        r = self.c.post('/api/login', json={'tipo_usuario': 'professor', 'email': 'ana@teste.com', 'senha': SENHA})
        self.assertEqual(r.status_code, 429)
        db.limpar_falhas_login('127.0.0.1|professor|ana@teste.com')
        r = self.c.post('/api/login', json={'tipo_usuario': 'professor', 'email': 'ana@teste.com', 'senha': SENHA})
        self.assertEqual(r.status_code, 200)

    def test_sem_token_e_logout_revoga(self):
        self.assertEqual(self.req('GET', '/api/alunos').status_code, 401)
        token = self.logar('coordenador', email='coord@teste.com')
        self.assertEqual(self.req('GET', '/api/estatisticas', token).status_code, 200)
        self.assertEqual(self.req('POST', '/api/logout', token).status_code, 200)
        self.assertEqual(self.req('GET', '/api/estatisticas', token).status_code, 401)

    def test_alterar_senha(self):
        r = self.req('POST', '/api/alterar-senha', self.aluno, senha_atual='aluno123', nova_senha='curta')
        self.assertEqual(r.status_code, 400)
        r = self.req('POST', '/api/alterar-senha', self.aluno, senha_atual='errada', nova_senha='novasenha1')
        self.assertEqual(r.status_code, 403)

    def test_respostas_nao_vazam_hash(self):
        for url in ('/api/professores', '/api/alunos', '/api/usuarios'):
            self.assertNotIn('$2b$', self.req('GET', url, self.admin).get_data(as_text=True))


class TestPermissoes(BaseApi):
    def test_usuarios_somente_admin(self):
        for token in (self.sec, self.coord, self.prof, self.aluno):
            self.assertEqual(self.req('GET', '/api/usuarios', token).status_code, 403)
        self.assertEqual(self.req('GET', '/api/auditoria', self.sec).status_code, 403)
        self.assertEqual(self.req('GET', '/api/auditoria', self.admin).status_code, 200)

    def test_cadastros_secretaria_sim_coordenador_nao(self):
        corpo = dict(nome='X', cpf='33333333333', serie_id=self.serie1, senha='aluno123')
        self.assertEqual(self.req('POST', '/api/alunos', self.coord, **corpo).status_code, 403)
        self.assertEqual(self.req('POST', '/api/alunos', self.prof, **corpo).status_code, 403)
        self.assertEqual(self.req('POST', '/api/alunos', self.aluno, **corpo).status_code, 403)
        self.assertEqual(self.req('POST', '/api/alunos', self.sec, **corpo).status_code, 201)

    def test_aluno_nao_lista_nem_ve_outros(self):
        self.assertEqual(self.req('GET', '/api/alunos', self.aluno).status_code, 403)
        self.assertEqual(self.req('GET', f'/api/alunos/{self.aluno2_id}', self.aluno).status_code, 403)
        self.assertEqual(self.req('GET', f'/api/alunos/{self.aluno_id}', self.aluno).status_code, 200)
        self.assertEqual(self.req('GET', '/api/notas', self.aluno).status_code, 403)
        self.assertEqual(self.req('GET', '/api/estatisticas', self.aluno).status_code, 403)
        self.assertEqual(self.req('GET', f'/api/professores/{self.prof_id}', self.aluno).status_code, 403)

    def test_professor_so_ve_suas_turmas(self):
        self.assertEqual(self.req('GET', f'/api/alunos?serie_id={self.serie1}', self.prof).status_code, 200)
        self.assertEqual(self.req('GET', f'/api/alunos?serie_id={self.serie2}', self.prof).status_code, 403)
        self.assertEqual(self.req('GET', f'/api/alunos/{self.aluno2_id}', self.prof).status_code, 403)
        ids = [a['id'] for a in self.req('GET', '/api/alunos', self.prof).get_json()]
        self.assertIn(self.aluno_id, ids)
        self.assertNotIn(self.aluno2_id, ids)
        self.assertEqual(self.req('GET', '/api/notas', self.prof).status_code, 400)
        self.assertEqual(self.req('GET', '/api/frequencia', self.prof).status_code, 400)

    def test_professor_nao_edita_outro_professor(self):
        r = self.req('PUT', f'/api/professores/{self.prof2_id}', self.prof, celular='1')
        self.assertEqual(r.status_code, 403)
        r = self.req('PUT', f'/api/professores/{self.prof_id}', self.prof, celular='11999990000', nome='Hacker', email='x@x.com')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(db.obter_professor_por_id(self.prof_id)['nome'], 'Prof Ana')

    def test_acesso_cruzado_por_id_igual_entre_tipos(self):
        # aluno e professor podem ter o mesmo id numérico; o papel do token é o que vale
        self.assertEqual(self.req('PUT', f'/api/professores/{self.aluno_id}', self.aluno, celular='1').status_code, 403)


class TestNotasFrequencia(BaseApi):
    def test_aluno_nao_lanca_nota_nem_frequencia(self):
        r = self.req('POST', '/api/notas', self.aluno, aluno_id=self.aluno_id, professor_id=self.prof_id,
                     disciplina='Matemática', bimestre=1, avm=10, avb=10)
        self.assertEqual(r.status_code, 403)
        r = self.req('POST', '/api/frequencia', self.aluno, aluno_id=self.aluno_id, data='2027-03-01', presente=True)
        self.assertEqual(r.status_code, 403)

    def test_secretaria_nao_lanca_nota(self):
        r = self.req('POST', '/api/notas', self.sec, aluno_id=self.aluno_id, professor_id=self.prof_id,
                     disciplina='Matemática', bimestre=1, avm=7, avb=7)
        self.assertEqual(r.status_code, 403)

    def test_professor_lanca_na_propria_disciplina_e_turma(self):
        corpo = dict(aluno_id=self.aluno_id, disciplina='Matemática', bimestre=1, avm=8, avb=6)
        r = self.req('POST', '/api/notas', self.prof, professor_id=self.prof2_id, **corpo)  # professor_id do corpo é ignorado
        self.assertEqual(r.status_code, 201, r.get_json())
        nota = [n for n in db.obter_notas_aluno(self.aluno_id) if n['bimestre'] == 1 and n['disciplina'] == 'Matemática'][0]
        self.assertEqual(nota['professor_id'], self.prof_id)
        self.assertEqual(nota['mb'], 7)
        r = self.req('POST', '/api/notas', self.prof, aluno_id=self.aluno_id, disciplina='Português', bimestre=1, avm=5, avb=5)
        self.assertEqual(r.status_code, 403)
        r = self.req('POST', '/api/notas', self.prof, aluno_id=self.aluno2_id, disciplina='Matemática', bimestre=1, avm=5, avb=5)
        self.assertEqual(r.status_code, 403)

    def test_validacoes_e_recuperacao_e_upsert(self):
        base = dict(aluno_id=self.aluno_id, disciplina='Matemática', bimestre=2)
        for invalido in (dict(avm=11, avb=5), dict(avm='abc'), dict(avm=-1)):
            self.assertEqual(self.req('POST', '/api/notas', self.prof, **base, **invalido).status_code, 400)
        self.assertEqual(self.req('POST', '/api/notas', self.prof, **base).status_code, 400)
        self.assertEqual(self.req('POST', '/api/notas', self.prof, aluno_id=self.aluno_id, disciplina='Matemática', bimestre=9, avm=5, avb=5).status_code, 400)
        self.req('POST', '/api/notas', self.prof, **base, avm=4, avb=6)
        self.req('POST', '/api/notas', self.prof, **base, avm=4, avb=6, rec=10)
        notas = [n for n in db.obter_notas_aluno(self.aluno_id) if n['bimestre'] == 2]
        self.assertEqual(len(notas), 1)  # mesma nota atualizada, sem duplicar
        self.assertEqual(notas[0]['mb'], 8.0)  # (maior(4,6)+10)/2

    def test_coordenador_lanca_com_professor(self):
        corpo = dict(aluno_id=self.aluno2_id, disciplina='Português', bimestre=1, avm=9, avb=9)
        self.assertEqual(self.req('POST', '/api/notas', self.coord, **corpo).status_code, 400)
        self.assertEqual(self.req('POST', '/api/notas', self.coord, professor_id=self.prof2_id, **corpo).status_code, 201)

    def test_listagem_de_notas_filtra_disciplinas_do_professor(self):
        self.req('POST', '/api/notas', self.coord, aluno_id=self.aluno_id, disciplina='Português', bimestre=3,
                 avm=5, avb=5, professor_id=self.prof2_id)
        self.req('POST', '/api/notas', self.prof, aluno_id=self.aluno_id, disciplina='Matemática', bimestre=3, avm=5, avb=5)
        nomes = {n['disciplina'] for n in self.req('GET', f'/api/notas?serie_id={self.serie1}', self.prof).get_json()}
        self.assertEqual(nomes, {'Matemática'})
        nomes_coord = {n['disciplina'] for n in self.req('GET', f'/api/notas?serie_id={self.serie1}', self.coord).get_json()}
        self.assertIn('Português', nomes_coord)
        self.assertEqual(self.req('GET', f'/api/notas/{self.aluno_id}', self.aluno).status_code, 200)
        self.assertEqual(self.req('GET', f'/api/notas/{self.aluno2_id}', self.aluno).status_code, 403)

    def test_frequencia_e_painel_do_aluno(self):
        for dia, presente in (('2027-03-01', True), ('2027-03-02', False), ('2027-03-06', True)):  # 06/03/2027 é sábado
            r = self.req('POST', '/api/frequencia', self.prof, aluno_id=self.aluno_id, data=dia, presente=presente)
            self.assertEqual(r.status_code, 201)
        self.assertEqual(self.req('POST', '/api/frequencia', self.prof, aluno_id=self.aluno_id, data='02/03/2027').status_code, 400)
        self.assertEqual(self.req('POST', '/api/frequencia', self.prof, aluno_id=self.aluno2_id, data='2027-03-01').status_code, 403)
        resumo = self.req('GET', '/api/aluno/frequencia', self.aluno).get_json()['resumo']
        self.assertEqual((resumo['dias_uteis_totais'], resumo['faltas_totais'], resumo['percentual_geral']), (2, 1, 50.0))
        self.assertEqual(self.req('GET', '/api/aluno/frequencia', self.prof).status_code, 403)
        self.req('POST', '/api/notas', self.prof, aluno_id=self.aluno_id, disciplina='Matemática', bimestre=4, avm=5, avb=5)
        self.assertTrue(self.req('GET', '/api/aluno/notas', self.aluno).get_json())

    def test_atividades(self):
        r = self.req('POST', '/api/atividades', self.prof, serie_id=self.serie1, titulo='Prova', data_entrega='2026-05-10')
        self.assertEqual(r.status_code, 201)
        ativ_id = r.get_json()['id']
        self.assertEqual(self.req('POST', '/api/atividades', self.prof, serie_id=self.serie2, titulo='X').status_code, 403)
        self.assertEqual(self.req('POST', '/api/atividades', self.aluno, serie_id=self.serie1, titulo='X').status_code, 403)
        titulos = [a['titulo'] for a in self.req('GET', '/api/atividades', self.aluno).get_json()]
        self.assertIn('Prova', titulos)
        self.assertEqual(self.req('DELETE', f'/api/atividades/{ativ_id}', self.prof2).status_code, 403)
        self.assertEqual(self.req('DELETE', f'/api/atividades/{ativ_id}', self.coord).status_code, 200)


class TestCadastrosEArquivoMorto(BaseApi):
    def test_cpf_duplicado_e_validacoes(self):
        r = self.req('POST', '/api/alunos', self.sec, nome='Dup', cpf='111.111.111-11', serie_id=self.serie1, senha='aluno123')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.req('POST', '/api/alunos', self.sec, nome='Y', cpf='123', serie_id=self.serie1, senha='aluno123').status_code, 400)
        self.assertEqual(self.req('POST', '/api/alunos', self.sec, nome='Y', cpf='99999999999', serie_id=9999, senha='aluno123').status_code, 400)
        self.assertEqual(self.req('POST', '/api/alunos', self.sec, nome='Y', cpf='99999999999', serie_id=self.serie1, senha='123').status_code, 400)
        self.assertEqual(self.req('POST', '/api/alunos', self.sec, nome='Y', cpf='99999999999', serie_id=self.serie1,
                                  senha='aluno123', foto='data:image/png;base64,AAAA').status_code, 400)

    def test_foto_salva_com_nome_aleatorio(self):
        foto = db.obter_aluno_por_id(self.aluno_id)['foto']
        self.assertRegex(foto, r'^[0-9a-f]{32}\.png$')
        # Foto de aluno (menor de idade) exige login e permissão sobre o aluno
        self.assertEqual(self.c.get(f'/fotos_alunos/{foto}').status_code, 401)
        r = self.c.get(f'/fotos_alunos/{foto}', headers={'Authorization': f'Bearer {self.sec}'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.mimetype, 'image/png')
        self.assertEqual(self.c.get('/fotos_alunos/../app.py', headers={'Authorization': f'Bearer {self.sec}'}).status_code, 404)

    def test_backup_somente_admin_e_sem_senhas(self):
        self.assertEqual(self.req('GET', '/api/backup', self.sec).status_code, 403)
        r = self.req('GET', '/api/backup', self.admin)
        self.assertEqual(r.status_code, 200)
        tabelas = r.get_json()['tabelas']
        self.assertIn('alunos', tabelas)
        self.assertNotIn('tokens_revogados', tabelas)
        self.assertFalse(any('senha' in registro for linhas in tabelas.values() for registro in linhas))

    def test_serie_com_alunos_nao_exclui(self):
        r = self.req('DELETE', f'/api/series/{self.serie2}', self.sec)
        self.assertEqual(r.status_code, 400)
        self.assertIn('aluno', r.get_json()['erro'])

    def test_ciclo_arquivo_morto(self):
        r = self.req('POST', '/api/alunos', self.sec, nome='Temp', cpf='44444444444', serie_id=self.serie1, senha='aluno123')
        aluno_id = r.get_json()['id']
        db.registrar_frequencia(aluno_id, '2026-04-01', True, '')
        db.registrar_nota(aluno_id, self.prof_id, 'Matemática', None, 1, '', 7.0, 9.0, None)

        self.assertEqual(self.req('DELETE', f'/api/alunos/{aluno_id}', self.coord).status_code, 403)
        self.assertEqual(self.req('DELETE', f'/api/alunos/{aluno_id}', self.sec, motivo='teste').status_code, 200)
        self.assertEqual(self.req('GET', f'/api/alunos/{aluno_id}', self.sec).status_code, 404)

        morto = self.req('GET', '/api/arquivo-morto', self.sec).get_json()
        self.assertIn(aluno_id, [a['id'] for a in morto['alunos']])
        self.assertNotIn('senha', morto['alunos'][0])
        self.assertEqual(self.req('GET', '/api/arquivo-morto', self.coord).status_code, 403)

        self.assertEqual(self.req('POST', f'/api/arquivo-morto/restaurar/aluno/{aluno_id}', self.sec).status_code, 200)
        self.assertEqual(db.obter_aluno_por_id(aluno_id)['nome'], 'Temp')
        self.assertEqual(len(db.obter_frequencia_aluno(aluno_id)), 1)
        self.assertEqual(db.obter_notas_aluno(aluno_id)[0]['mb'], 8.0)
        self.assertEqual(self.req('POST', f'/api/arquivo-morto/restaurar/aluno/{aluno_id}', self.sec).status_code, 404)

    def test_ciclo_professor_arquivo_morto(self):
        r = self.req('POST', '/api/professores', self.sec, nome='Temp', email='temp@teste.com', senha=SENHA)
        pid = r.get_json()['id']
        self.assertEqual(self.req('POST', '/api/professores', self.sec, nome='Dup', email='temp@teste.com', senha=SENHA).status_code, 400)
        self.assertEqual(self.req('DELETE', f'/api/professores/{pid}', self.sec).status_code, 200)
        self.assertEqual(self.req('POST', f'/api/arquivo-morto/restaurar/professor/{pid}', self.sec).status_code, 200)
        self.logar('professor', email='temp@teste.com')  # senha preservada

    def test_edicao_de_aluno(self):
        r = self.req('PUT', f'/api/alunos/{self.aluno2_id}', self.sec, telefone='1199', serie_id=self.serie2, responsavel='Mãe')
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(db.obter_aluno_por_id(self.aluno2_id)['responsavel'], 'Mãe')
        self.assertEqual(self.req('PUT', f'/api/alunos/{self.aluno2_id}', self.coord, telefone='1').status_code, 403)

    def test_gestao_de_usuarios_protege_ultimo_admin(self):
        me = db.verificar_login_usuario('admin@teste.com', 'SenhaAdmin#2026')['id']
        self.assertEqual(self.req('DELETE', f'/api/usuarios/{me}', self.admin).status_code, 400)
        self.assertEqual(self.req('PUT', f'/api/usuarios/{me}', self.admin, ativo=False).status_code, 400)
        r = self.req('POST', '/api/usuarios', self.admin, nome='Fraco', email='fraco@teste.com', senha='123', papel='secretaria')
        self.assertEqual(r.status_code, 400)
        r = self.req('POST', '/api/usuarios', self.admin, nome='Z', email='z@teste.com', senha=SENHA, papel='dono')
        self.assertEqual(r.status_code, 400)
        r = self.req('POST', '/api/usuarios', self.admin, nome='Desat', email='desat@teste.com', senha=SENHA, papel='secretaria')
        uid = r.get_json()['id']
        self.req('PUT', f'/api/usuarios/{uid}', self.admin, ativo=False)
        resp = self.c.post('/api/login', json={'tipo_usuario': 'secretaria', 'email': 'desat@teste.com', 'senha': SENHA})
        self.assertEqual(resp.status_code, 401)


class TestEstruturaAcademicaHttp(BaseApi):
    def test_niveis_padrao_e_ano_letivo(self):
        nomes = [n['nome'] for n in self.req('GET', '/api/niveis', self.sec).get_json()]
        self.assertEqual(nomes[:2], ['Jardim 1', 'Jardim 2'])
        self.assertEqual(nomes[-1], '5º Ano')
        anos = {a['ano']: a for a in self.req('GET', '/api/anos-letivos', self.sec).get_json()}
        self.assertEqual(anos[2027]['status'], 'ativo')
        self.assertEqual(anos[2027]['total_turmas'], 2)
        self.assertEqual(self.req('POST', '/api/anos-letivos', self.prof, ano=2040).status_code, 403)
        self.assertEqual(self.req('POST', '/api/anos-letivos', self.sec, ano=1900).status_code, 400)
        self.assertEqual(self.req('POST', '/api/anos-letivos', self.sec, ano=2027).status_code, 400)

    def test_turma_com_vagas_e_nivel(self):
        niveis = {n['nome']: n['id'] for n in self.req('GET', '/api/niveis', self.sec).get_json()}
        r = self.req('POST', '/api/series', self.sec, nome='3º Ano A', ano=2027, nivel_id=niveis['3º Ano'],
                     turno='tarde', sala='12', vagas=1)
        turma_id = r.get_json()['id']
        turma = self.req('GET', f'/api/series/{turma_id}', self.sec).get_json()
        self.assertEqual((turma['nivel_nome'], turma['turno'], turma['vagas'], turma['ocupacao']), ('3º Ano', 'tarde', 1, 0))
        base = dict(cpf='55555555555', serie_id=turma_id, senha='aluno123')
        self.assertEqual(self.req('POST', '/api/alunos', self.sec, nome='A', **base).status_code, 201)
        r = self.req('POST', '/api/alunos', self.sec, nome='B', **{**base, 'cpf': '66666666666'})
        self.assertEqual(r.status_code, 400)
        self.assertIn('lotada', r.get_json()['erro'])
        self.assertEqual(self.req('POST', '/api/series', self.sec, nome='X', ano=2027, turno='noite').status_code, 400)

    def test_historico_retroativo_e_boletim(self):
        r = self.req('POST', '/api/alunos', self.sec, nome='Retro', cpf='77777777777', serie_id=self.serie2, senha='aluno123')
        aluno_id = r.get_json()['id']
        corpo = dict(ano=2026, serie_nome='1º Ano', escola='Escola Anterior', cidade_uf='Recife/PE', resultado='aprovado',
                     frequencia_percentual=96, disciplinas=[
                         dict(disciplina='Matemática', b1=7, b2=8, b3=6, b4=7),
                         dict(disciplina='Português', b1=9, b2=9, b3=9, b4=9, faltas=2)])
        self.assertEqual(self.req('POST', f'/api/alunos/{aluno_id}/historico', self.prof, **corpo).status_code, 403)
        r = self.req('POST', f'/api/alunos/{aluno_id}/historico', self.sec, **corpo)
        self.assertEqual(r.status_code, 201, r.get_json())
        hist_id = r.get_json()['id']
        self.assertEqual(self.req('POST', f'/api/alunos/{aluno_id}/historico', self.sec, **corpo).status_code, 400)
        self.assertEqual(self.req('POST', f'/api/alunos/{aluno_id}/historico', self.sec, **{**corpo, 'ano': 2025, 'resultado': 'x'}).status_code, 400)
        self.assertEqual(self.req('POST', f'/api/alunos/{aluno_id}/historico', self.sec,
                                  **{**corpo, 'ano': 2025, 'disciplinas': [dict(disciplina='X', b1=11)]}).status_code, 400)

        dados = self.req('GET', f'/api/alunos/{aluno_id}/historico', self.coord).get_json()
        retro = dados['anos'][0]
        self.assertEqual((retro['ano'], retro['origem'], retro['escola']), (2026, 'retroativo', 'Escola Anterior'))
        self.assertEqual(retro['disciplinas'][0]['media_final'], 7.0)  # média calculada dos bimestres
        self.assertEqual(retro['media_geral'], 8.0)
        self.assertEqual(dados['anos'][-1]['origem'], 'andamento')  # 2027 em curso aparece no histórico

        boletim = self.req('GET', f'/api/alunos/{aluno_id}/boletim?ano=2026', self.sec).get_json()['boletim']
        self.assertEqual(boletim['serie_nome'], '1º Ano')
        self.assertEqual(self.req('GET', f'/api/alunos/{aluno_id}/boletim?ano=1999', self.sec).status_code, 404)
        self.assertEqual(self.req('GET', f'/api/alunos/{aluno_id}/historico', self.prof).status_code, 403)
        self.assertEqual(self.req('GET', f'/api/alunos/{self.aluno2_id}/historico', self.aluno).status_code, 403)
        self.assertEqual(self.req('GET', f'/api/alunos/{self.aluno_id}/historico', self.aluno).status_code, 200)

        corpo['escola'] = 'Outra Escola'
        self.assertEqual(self.req('PUT', f'/api/alunos/{aluno_id}/historico/{hist_id}', self.sec, **corpo).status_code, 200)
        self.assertEqual(self.req('DELETE', f'/api/alunos/{aluno_id}/historico/{hist_id}', self.sec).status_code, 200)
        self.assertEqual(self.req('DELETE', f'/api/alunos/{aluno_id}/historico/{hist_id}', self.sec).status_code, 404)

    def test_responsaveis(self):
        r = self.req('POST', '/api/alunos', self.sec, nome='ComResp', cpf='88888888888', serie_id=self.serie2,
                     senha='aluno123', responsavel='Maria', cpf_responsavel='123.456.789-09', telefone='8199')
        aluno_id = r.get_json()['id']
        lista = self.req('GET', f'/api/alunos/{aluno_id}/responsaveis', self.sec).get_json()
        self.assertEqual((lista[0]['nome'], lista[0]['principal']), ('Maria', True))
        r = self.req('POST', f'/api/alunos/{aluno_id}/responsaveis', self.sec, nome='João', cpf='98765432100',
                     parentesco='pai', financeiro=True, principal=True)
        self.assertEqual(r.status_code, 201, r.get_json())
        self.assertEqual(db.obter_aluno_por_id(aluno_id)['responsavel'], 'João')  # campo legado acompanha o principal
        self.assertEqual(self.req('POST', f'/api/alunos/{aluno_id}/responsaveis', self.sec, nome='X', parentesco='vizinho').status_code, 400)
        self.assertEqual(self.req('POST', f'/api/alunos/{aluno_id}/responsaveis', self.coord, nome='Y').status_code, 403)
        self.assertEqual(self.req('GET', f'/api/alunos/{aluno_id}/responsaveis', self.prof).status_code, 403)
        joao = r.get_json()['id']
        self.assertEqual(self.req('DELETE', f'/api/alunos/{aluno_id}/responsaveis/{joao}', self.sec).status_code, 200)
        self.assertEqual(db.obter_aluno_por_id(aluno_id)['responsavel'], 'Maria')

    def test_permissoes_de_encerramento_e_rematricula(self):
        ano_id = db.ano_letivo_ativo()['id']
        self.assertEqual(self.req('POST', f'/api/anos-letivos/{ano_id}/encerrar', self.sec).status_code, 403)
        self.assertEqual(self.req('POST', '/api/rematriculas', self.coord, aluno_id=self.aluno_id, ano_letivo_id=ano_id).status_code, 403)
        self.assertEqual(self.req('PUT', f'/api/matriculas/1/resultado', self.sec, resultado='aprovado', motivo='x').status_code, 403)
        previa = self.req('GET', f'/api/rematriculas/previa?ano_letivo_id={ano_id}', self.sec)
        self.assertEqual(previa.status_code, 200)
        self.assertEqual(self.req('GET', '/api/rematriculas/previa', self.sec).status_code, 400)

    def test_aluno_ve_so_o_ano_corrente(self):
        nota_id = db.registrar_nota(self.aluno_id, self.prof_id, 'Geografia', None, 1, '', 5.0, 5.0, None,
                                    ano_letivo_id=999)  # lançamento de outro ano letivo
        corrente = {n['id'] for n in self.req('GET', '/api/aluno/notas', self.aluno).get_json()}
        todos = {n['id'] for n in self.req('GET', f'/api/notas/{self.aluno_id}?ano_letivo_id=todos', self.sec).get_json()}
        self.assertNotIn(nota_id, corrente)
        self.assertIn(nota_id, todos)


class TestPrazosHttp(BaseApi):
    """Professor limitado pelo prazo do bimestre; coordenação corrige e reabre."""

    def setUp(self):
        hoje = date.today()
        d = lambda dias: (hoje + timedelta(days=dias)).isoformat()
        ano_id = db.ano_letivo_ativo()['id']
        self.ano_id = ano_id
        db.salvar_prazos(ano_id, [
            {'bimestre': 1, 'periodo_inicio': '2027-02-01', 'periodo_fim': '2027-04-30',
             'lancamento_inicio': d(-60), 'lancamento_fim': d(-1)},      # fechado
            {'bimestre': 2, 'periodo_inicio': '2027-05-01', 'periodo_fim': '2027-07-31',
             'lancamento_inicio': d(-1), 'lancamento_fim': d(30)},       # aberto
            {'bimestre': 3, 'periodo_inicio': '2027-08-01', 'periodo_fim': '2027-10-31',
             'lancamento_inicio': d(10), 'lancamento_fim': d(40)}])      # ainda não abriu
        self.amanha = d(1)

    def tearDown(self):
        db.executar('DELETE FROM prazos_lancamento')
        db.executar('DELETE FROM reaberturas_prazo')

    def nota(self, token, bimestre, **extra):
        return self.req('POST', '/api/notas', token, aluno_id=self.aluno_id, disciplina='Matemática',
                        bimestre=bimestre, avm=7, avb=7, **extra)

    def test_professor_so_lanca_com_prazo_aberto(self):
        self.assertEqual(self.nota(self.prof, 2).status_code, 201)
        r = self.nota(self.prof, 1)
        self.assertEqual(r.status_code, 409)
        self.assertIn('Solicite a reabertura', r.get_json()['erro'])
        self.assertEqual(self.nota(self.prof, 3).status_code, 409)
        r = self.req('POST', '/api/frequencia', self.prof, aluno_id=self.aluno_id, data='2027-03-01', presente=True)
        self.assertEqual(r.status_code, 409)  # 1º bimestre
        r = self.req('POST', '/api/frequencia', self.prof, aluno_id=self.aluno_id, data='2027-06-01', presente=True)
        self.assertEqual(r.status_code, 201)
        r = self.req('POST', '/api/atividades', self.prof, serie_id=self.serie1, titulo='Prova', data_entrega='2027-03-05')
        self.assertEqual(r.status_code, 409)
        r = self.req('POST', '/api/atividades', self.prof, serie_id=self.serie1, titulo='Passeio', data_entrega='2027-06-05',
                     hora_inicio='08:00', hora_fim='09:30', tipo='aula')
        self.assertEqual(r.status_code, 201)
        ativ = [a for a in self.req('GET', '/api/atividades?serie_id=%d' % self.serie1, self.prof).get_json() if a['titulo'] == 'Passeio'][0]
        self.assertEqual((ativ['hora_inicio'], ativ['tipo']), ('08:00', 'aula'))
        self.assertEqual(self.req('POST', '/api/atividades', self.prof, serie_id=self.serie1, titulo='X', hora_inicio='25:00').status_code, 400)

    def test_coordenacao_e_administracao_lancam_fora_do_prazo(self):
        for token in (self.coord, self.admin):
            self.assertEqual(self.nota(token, 1).status_code, 201)  # professor inferido (titular da disciplina)
        nota = [n for n in db.obter_notas_aluno(self.aluno_id) if n['bimestre'] == 1 and n['disciplina'] == 'Matemática'][0]
        self.assertEqual(nota['professor_id'], self.prof_id)
        r = self.req('POST', '/api/frequencia', self.coord, aluno_id=self.aluno_id, data='2027-03-01', presente=False)
        self.assertEqual(r.status_code, 201)
        r = self.req('POST', '/api/atividades', self.coord, serie_id=self.serie1, titulo='Revisão', data_entrega='2027-03-05',
                     professor_id=self.prof_id)
        self.assertEqual(r.status_code, 201)
        # sem professor vinculado à disciplina e sem professor_id, a coordenação precisa informar quem
        r = self.req('POST', '/api/notas', self.coord, aluno_id=self.aluno_id, disciplina='Português', bimestre=1, avm=5, avb=5)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.nota(self.sec, 1).status_code, 403)

    def test_reabertura_pela_coordenacao(self):
        url = f'/api/anos-letivos/{self.ano_id}/reaberturas'
        corpo = dict(bimestre=1, professor_id=self.prof_id, ate=self.amanha, motivo='Faltaram notas')
        for token in (self.prof, self.sec, self.aluno):
            self.assertEqual(self.req('POST', url, token, **corpo).status_code, 403)
        self.assertEqual(self.req('POST', url, self.coord, **{**corpo, 'motivo': ''}).status_code, 400)
        self.assertEqual(self.req('POST', url, self.coord, **{**corpo, 'ate': '2020-01-01'}).status_code, 400)
        r = self.req('POST', url, self.coord, **corpo)
        self.assertEqual(r.status_code, 201, r.get_json())
        reabertura_id = r.get_json()['id']

        self.assertEqual(self.nota(self.prof, 1).status_code, 201)  # professor continua de onde parou
        self.assertEqual(self.nota(self.prof2, 1).status_code, 403)  # outro professor não leciona essa disciplina/turma
        situacao = {p['bimestre']: p['situacao'] for p in self.req('GET', f'/api/prazos?serie_id={self.serie1}', self.prof).get_json()['prazos']}
        self.assertEqual(situacao, {1: 'reaberto', 2: 'aberto', 3: 'futuro'})

        self.assertEqual(self.req('DELETE', f'/api/reaberturas/{reabertura_id}', self.sec).status_code, 403)
        self.assertEqual(self.req('DELETE', f'/api/reaberturas/{reabertura_id}', self.coord).status_code, 200)
        self.assertEqual(self.nota(self.prof, 1).status_code, 409)

    def test_gestao_dos_prazos(self):
        url = f'/api/anos-letivos/{self.ano_id}/prazos'
        for token in (self.prof, self.sec):
            self.assertEqual(self.req('GET', url, token).status_code, 403)
            self.assertEqual(self.req('PUT', url, token, prazos=[]).status_code, 403)
        dados = self.req('GET', url, self.coord).get_json()
        self.assertEqual([p['bimestre'] for p in dados['prazos']], [1, 2, 3])
        # a coordenação estende o prazo do 1º bimestre para todos
        novo = dict(bimestre=1, periodo_inicio='2027-02-01', periodo_fim='2027-04-30',
                    lancamento_inicio=dados['prazos'][0]['lancamento_inicio'], lancamento_fim=self.amanha)
        self.assertEqual(self.req('PUT', url, self.coord, prazos=[novo]).status_code, 200)
        self.assertEqual(self.nota(self.prof, 1).status_code, 201)
        invalido = {**novo, 'lancamento_inicio': '2027-09-01', 'lancamento_fim': '2027-01-01'}
        self.assertEqual(self.req('PUT', url, self.coord, prazos=[invalido]).status_code, 400)
        self.assertEqual(self.req('POST', url + '/gerar', self.coord).status_code, 400)  # já existem
        self.assertEqual(self.req('GET', f'/api/prazos?serie_id={self.serie2}', self.prof).status_code, 403)
        self.assertEqual(self.req('GET', f'/api/series/{self.serie1}/professores', self.coord).status_code, 200)


class TestFichaIndividual(BaseApi):
    def test_ficha_preenchida_com_notas_e_faltas(self):
        self.req('POST', '/api/notas', self.prof, aluno_id=self.aluno_id, disciplina='Matemática', bimestre=1, avm=9, avb=7)
        self.req('POST', '/api/frequencia', self.prof, aluno_id=self.aluno_id, data='2027-03-03', presente=False)
        r = self.req('GET', f'/api/alunos/{self.aluno_id}/ficha', self.prof)
        self.assertEqual(r.status_code, 200, r.get_json())
        corpo = r.get_json()
        self.assertEqual(corpo['escola']['logo'], 'imagens/logo.png')
        self.assertNotIn('cpf', corpo['aluno'])  # professor não vê documentos pessoais
        ficha = corpo['ficha']
        mat = next(d for d in ficha['disciplinas'] if d['disciplina'] == 'Matemática')
        self.assertEqual(mat['bimestres'][0]['nota'], 8.0)
        self.assertEqual(mat['bimestres'][0]['avm'], 9)
        self.assertGreaterEqual(ficha['frequencia_total']['faltas'], 1)
        self.assertEqual(sum(b['faltas'] for b in ficha['frequencia']), ficha['frequencia_total']['faltas'])
        self.assertEqual(ficha['historico'][-1]['resultado'], 'em_andamento')
        self.assertIn('cpf', self.req('GET', f'/api/alunos/{self.aluno_id}/ficha', self.sec).get_json()['aluno'])

    def test_permissoes_da_ficha(self):
        self.assertEqual(self.req('GET', f'/api/alunos/{self.aluno_id}/ficha', self.aluno).status_code, 200)
        self.assertEqual(self.req('GET', f'/api/alunos/{self.aluno2_id}/ficha', self.aluno).status_code, 403)
        self.assertEqual(self.req('GET', f'/api/alunos/{self.aluno2_id}/ficha', self.prof).status_code, 403)
        self.assertEqual(self.req('GET', f'/api/alunos/{self.aluno_id}/ficha?ano=1999', self.sec).status_code, 400)
        self.assertEqual(self.c.get(f'/api/alunos/{self.aluno_id}/ficha').status_code, 401)

    def test_naturalidade_para_o_certificado(self):
        r = self.req('PUT', f'/api/alunos/{self.aluno_id}', self.sec, naturalidade='Maceió/AL')
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(self.req('GET', f'/api/alunos/{self.aluno_id}/historico', self.sec).get_json()['aluno']['naturalidade'], 'Maceió/AL')

    def test_dados_da_escola(self):
        r = self.req('GET', '/api/escola', self.prof)
        self.assertEqual(r.status_code, 200)
        self.assertIn('nome', r.get_json())
        self.assertEqual(self.c.get('/api/escola').status_code, 401)
        self.assertEqual(self.c.get('/documentos.js').status_code, 200)


class TestEstaticos(BaseApi):
    def test_arquivos_sensiveis_nao_sao_servidos(self):
        for caminho in ('/app.py', '/escola.db', '/.env', '/config.py', '/requirements.txt', '/../app.py', '/banco_dados.py'):
            self.assertIn(self.c.get(caminho).status_code, (403, 404), caminho)
        self.assertEqual(self.c.get('/index.html').status_code, 200)
        self.assertEqual(self.c.get('/estilo.css').status_code, 200)
        self.assertEqual(self.c.get('/').status_code, 200)

    def test_erros_de_entrada(self):
        r = self.req('POST', '/api/series', self.sec, nome='A', ano='x')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.c.post('/api/login', data='nao-json', content_type='text/plain').status_code, 400)


class TestSaudeESeguranca(BaseApi):
    def test_health_informa_banco(self):
        r = self.c.get('/api/health')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()['status'], 'ok')
        self.assertIn(r.get_json()['banco'], ('sqlite', 'postgresql'))

    def test_cabecalhos_de_seguranca(self):
        r = self.c.get('/index.html')
        csp = r.headers.get('Content-Security-Policy', '')
        self.assertIn("default-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("object-src 'none'", csp)


class TestConfiguracaoProducao(unittest.TestCase):
    """Em produção (ou no Render) o app não pode subir com chaves padrão nem sem PostgreSQL."""

    def _carregar_config(self, **variaveis):
        import importlib
        import os
        import config
        nomes = ('RENDER', 'FLASK_ENV', 'PRODUCTION', 'SECRET_KEY', 'JWT_SECRET_KEY', 'ADMIN_PASSWORD',
                 'DATABASE_URL', 'PERMITIR_SQLITE_EM_PRODUCAO', 'CORS_ORIGINS')
        antes = {n: os.environ.get(n) for n in nomes}
        try:
            for n in nomes:
                os.environ.pop(n, None)
            os.environ.update(variaveis)
            importlib.reload(config)
            try:
                config.validar_configuracao_producao()
                return config.PRODUCTION, None
            except RuntimeError as e:
                return config.PRODUCTION, str(e)
        finally:
            for n, v in antes.items():
                if v is None:
                    os.environ.pop(n, None)
                else:
                    os.environ[n] = v
            importlib.reload(config)

    def test_render_ativa_producao_e_exige_chaves_e_banco(self):
        producao, problema = self._carregar_config(RENDER='true')
        self.assertTrue(producao)
        for nome in ('SECRET_KEY', 'JWT_SECRET_KEY', 'ADMIN_PASSWORD', 'DATABASE_URL'):
            self.assertIn(nome, problema or '')

    def test_producao_completa_e_aceita(self):
        producao, problema = self._carregar_config(
            RENDER='true', SECRET_KEY='s' * 40, JWT_SECRET_KEY='j' * 40, ADMIN_PASSWORD='SenhaForte#1',
            DATABASE_URL='postgresql://u:p@pooler.supabase.com:6543/postgres')
        self.assertTrue(producao)
        self.assertIsNone(problema)  # CORS_ORIGINS deixou de ser obrigatório


if __name__ == '__main__':
    unittest.main()
