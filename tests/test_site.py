"""Páginas públicas Equipe e Eventos: alimentadas pelo painel, sem dados pessoais."""
from datetime import date, timedelta

from tests.test_api import BaseApi, SENHA


class TestSitePublico(BaseApi):
    def test_equipe_mostra_so_primeiro_nome_turma_e_materia(self):
        r = self.req('POST', '/api/professores', self.sec, nome='Mariana Souza Lima', email='judo@teste.com',
                     senha=SENHA, cpf='12345678909', celular='(82) 98888-7777', endereco='Rua Secreta, 1',
                     disciplinas=[self.por], site_exibicao='materia')
        self.assertEqual(r.status_code, 201, r.get_json())
        self.req('POST', '/api/equipe-apoio', self.sec, nome='Fernanda Alves', funcao='Auxiliar de Sala')

        r = self.c.get('/api/site/equipe')  # sem login
        self.assertEqual(r.status_code, 200)
        corpo = r.get_json()
        texto = r.get_data(as_text=True)
        for dado_pessoal in ('Souza', '@teste.com', '123', '98888', 'Rua Secreta', 'Alves'):
            self.assertNotIn(dado_pessoal, texto)
        self.assertIn({'nome': 'Ana', 'turmas': ['1º Ano A']}, corpo['professores'])
        self.assertIn({'nome': 'Mariana', 'materias': ['Português']}, corpo['especialistas'])
        self.assertIn({'nome': 'Fernanda', 'funcao': 'Auxiliar de Sala'}, corpo['apoio'])

    def test_professor_oculto_e_excluido_saem_do_site(self):
        r = self.req('POST', '/api/professores', self.sec, nome='Zelia Oculta', email='zelia@teste.com',
                     senha=SENHA, series=[self.serie2])
        zelia = r.get_json()['id']
        nomes = lambda: [p['nome'] for p in self.c.get('/api/site/equipe').get_json()['professores']]
        self.assertIn('Zelia', nomes())
        self.assertEqual(self.req('PUT', f'/api/professores/{zelia}', self.sec, site_exibicao='oculto').status_code, 200)
        self.assertNotIn('Zelia', nomes())
        self.req('PUT', f'/api/professores/{zelia}', self.sec, site_exibicao='turma')
        self.assertEqual(self.req('DELETE', f'/api/professores/{zelia}', self.sec).status_code, 200)
        self.assertNotIn('Zelia', nomes())
        self.assertEqual(self.req('PUT', f'/api/professores/{self.prof_id}', self.sec,
                                  site_exibicao='qualquer').status_code, 400)

    def test_eventos_passados_nao_aparecem(self):
        hoje = date.today()
        futuro = (hoje + timedelta(days=10)).isoformat()
        passado = (hoje - timedelta(days=10)).isoformat()
        r = self.req('POST', '/api/eventos', self.coord, titulo='Festa Junina', data=futuro, horario='15h às 18h')
        self.assertEqual(r.status_code, 201, r.get_json())
        evento = r.get_json()['id']
        self.req('POST', '/api/eventos', self.sec, titulo='Evento Antigo', data=passado)
        titulos = [e['titulo'] for e in self.c.get('/api/site/eventos').get_json()]
        self.assertIn('Festa Junina', titulos)
        self.assertNotIn('Evento Antigo', titulos)
        self.assertEqual(self.req('PUT', f'/api/eventos/{evento}', self.sec, titulo='Festa Junina 2027',
                                  data=futuro).status_code, 200)
        self.assertEqual(self.req('POST', '/api/eventos', self.sec, titulo='Sem data').status_code, 400)
        self.assertEqual(self.req('DELETE', f'/api/eventos/{evento}', self.sec).status_code, 200)
        self.assertNotIn('Festa Junina 2027', [e['titulo'] for e in self.c.get('/api/site/eventos').get_json()])

    def test_permissoes_do_painel(self):
        for token in (None, self.prof, self.aluno):
            self.assertIn(self.req('POST', '/api/eventos', token, titulo='X', data='2030-01-01').status_code,
                          (401, 403))
            self.assertIn(self.req('POST', '/api/equipe-apoio', token, nome='X', funcao='Y').status_code,
                          (401, 403))
        self.assertEqual(self.req('POST', '/api/equipe-apoio', self.coord, nome='X', funcao='Y').status_code, 403)


class TestArquivosDoSite(BaseApi):
    def test_robots_e_sitemap(self):
        r = self.c.get('/robots.txt')
        self.assertEqual(r.status_code, 200)
        self.assertIn('Disallow: /api/', r.get_data(as_text=True))
        self.assertIn('/sitemap.xml', r.get_data(as_text=True))
        r = self.c.get('/sitemap.xml')
        self.assertEqual(r.status_code, 200)
        self.assertIn('/galeria.html</loc>', r.get_data(as_text=True))

    def test_pagina_404_amigavel_e_api_continua_json(self):
        for caminho in ('/pagina-que-nao-existe', '/nada.html', '/config.py'):
            r = self.c.get(caminho)
            self.assertEqual(r.status_code, 404)
            self.assertIn('Página não encontrada', r.get_data(as_text=True))
        r = self.c.get('/api/rota-que-nao-existe')
        self.assertEqual(r.status_code, 404)
        self.assertIn('erro', r.get_json())

    def test_cache_dos_arquivos(self):
        self.assertIn('max-age=604800', self.c.get('/imagens/otimizadas/logo-240.webp').headers['Cache-Control'])
        self.assertIn('max-age=3600', self.c.get('/estilo.css').headers['Cache-Control'])
        self.assertEqual(self.c.get('/index.html').headers['Cache-Control'], 'no-cache')
        self.assertEqual(self.req('GET', '/api/alunos', self.sec).headers['Cache-Control'], 'no-store')
