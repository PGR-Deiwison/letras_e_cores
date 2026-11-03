"""Testes da estrutura acadêmica (ano letivo, matrícula, resultado, rematrícula, histórico) direto na camada de dados."""
import os
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta

os.environ.pop('DATABASE_URL', None)

from banco_dados import BancoDados, ErroNegocio, ErroPendencias  # noqa: E402


class BaseAcademico(unittest.TestCase):
    def setUp(self):
        self.arquivo = os.path.join(tempfile.mkdtemp(), 'academico.db')
        self.db = BancoDados(self.arquivo, database_url='')
        db = self.db
        self.mat = db.adicionar_disciplina('Matemática')
        self.por = db.adicionar_disciplina('Português')
        self.niveis = {n['nome']: n['id'] for n in db.listar_niveis()}
        for nivel in ('1º Ano', '2º Ano'):
            db.definir_grade(self.niveis[nivel], [{'disciplina_id': self.mat}, {'disciplina_id': self.por}])
        self.prof = db.adicionar_professor('Prof', 'prof@teste.com', 'Senha#12345')

        self.t2027 = {nome: db.adicionar_serie(nome, 2027, nivel_id=self.niveis[nivel], turno='manha')
                      for nome, nivel in (('Jardim 2 A', 'Jardim 2'), ('1º Ano A', '1º Ano'),
                                          ('2º Ano A', '2º Ano'), ('5º Ano A', '5º Ano'))}
        self.ano2027 = db.obter_ano_letivo_por_ano(2027)['id'] if hasattr(db, 'obter_ano_letivo_por_ano') else \
            db.ano_letivo_ativo()['id']
        for turma in self.t2027.values():
            db.adicionar_serie_professor(self.prof, turma)

    def aluno(self, nome, turma, cpf=None):
        cpf = cpf or f'{abs(hash(nome)) % 10**11:011d}'
        return self.db.adicionar_aluno(nome, '', cpf, '', '', 'aluno123', self.t2027[turma])['id']

    def lancar(self, aluno_id, valor, disciplinas=('Matemática', 'Português'), bimestres=(1, 2, 3, 4)):
        for disciplina in disciplinas:
            for bimestre in bimestres:
                self.db.registrar_nota(aluno_id, self.prof, disciplina, None, bimestre, '', valor, valor, None)

    def virar_ano(self, ano=2028):
        """Encerra o ano ativo, cria o seguinte com as mesmas turmas e o ativa."""
        db = self.db
        db.encerrar_ano_letivo(db.ano_letivo_ativo()['id'], forcar=True)
        novo = db.criar_ano_letivo(ano)
        db.copiar_turmas(novo, self.ano2027, copiar_professores=True)
        return novo

    def turmas_do_ano(self, ano_id):
        return {t['nome']: t['id'] for t in self.db.listar_series(ano_id)}


class TestResultadoERematricula(BaseAcademico):
    def test_aprovado_e_promovido_automaticamente(self):
        db = self.db
        aluno = self.aluno('Ana', '1º Ano A')
        self.lancar(aluno, 8)
        resumo = db.encerrar_ano_letivo(self.ano2027)
        self.assertEqual(resumo, {'aprovados': 1, 'reprovados': 0, 'pendentes': 0})

        matricula = db.listar_matriculas_aluno(aluno)[0]
        self.assertEqual((matricula['status'], matricula['resultado'], matricula['media_geral']), ('aprovado', 'aprovado', 8.0))
        historico = db.listar_historicos(aluno)[0]
        self.assertEqual((historico['ano'], historico['origem'], historico['serie_nome']), (2027, 'sistema', '1º Ano'))
        self.assertEqual(historico['disciplinas'][0]['b1'], 8.0)

        novo = db.criar_ano_letivo(2028)
        db.copiar_turmas(novo, self.ano2027)
        turmas = self.turmas_do_ano(novo)
        previa = {i['aluno_id']: i for i in db.previa_rematricula(novo)}
        self.assertEqual((previa[aluno]['nivel_destino'], previa[aluno]['turma_sugerida']), ('2º Ano', '2º Ano A'))

        resultado = db.rematricular(aluno, novo)
        self.assertEqual((resultado['serie_nome'], resultado['concluido']), ('2º Ano A', False))
        self.assertEqual(db.obter_aluno_por_id(aluno)['serie_id'], turmas['2º Ano A'])
        ultima = db.listar_matriculas_aluno(aluno)[-1]
        self.assertEqual((ultima['ano'], ultima['tipo'], ultima['status']), (2028, 'rematricula', 'cursando'))
        with self.assertRaises(ErroNegocio):
            db.rematricular(aluno, novo)  # já rematriculado

        db.ativar_ano_letivo(novo)
        db.registrar_nota(aluno, self.prof, 'Matemática', None, 1, '', 3.0, 3.0, None)
        notas = {(n['ano_letivo_id'], n['bimestre']): n['mb'] for n in db.obter_notas_aluno(aluno, None)
                 if n['disciplina'] == 'Matemática'}
        self.assertEqual(notas[(self.ano2027, 1)], 8.0)  # ano anterior intacto
        self.assertEqual(notas[(novo, 1)], 3.0)
        anos = [(a['ano'], a['origem']) for a in db.historico_completo(aluno)]
        self.assertEqual(anos, [(2027, 'sistema'), (2028, 'andamento')])

    def test_reprovado_repete_o_nivel(self):
        db = self.db
        aluno = self.aluno('Bia', '1º Ano A')
        self.lancar(aluno, 4)
        db.encerrar_ano_letivo(self.ano2027)
        self.assertEqual(db.listar_matriculas_aluno(aluno)[0]['status'], 'reprovado')
        novo = db.criar_ano_letivo(2028)
        db.copiar_turmas(novo, self.ano2027)
        self.assertEqual(db.rematricular(aluno, novo)['serie_nome'], '1º Ano A')

    def test_reprovacao_por_frequencia(self):
        db = self.db
        aluno = self.aluno('Caio', '1º Ano A')
        self.lancar(aluno, 9)
        datas = ['2027-03-01', '2027-03-02', '2027-03-03', '2027-03-04']  # seg a qui
        for i, data in enumerate(datas):
            db.registrar_frequencia(aluno, data, presente=(i == 0), observacao='')
        resultados = db.listar_resultados_ano(self.ano2027)
        self.assertEqual(resultados[0]['frequencia_percentual'], 25.0)
        self.assertEqual(resultados[0]['resultado'], 'reprovado')
        self.assertIn('Frequência', resultados[0]['motivos'][0])

    def test_decisao_do_conselho_sobrepoe_o_calculo(self):
        db = self.db
        aluno = self.aluno('Davi', '1º Ano A')
        self.lancar(aluno, 4)
        matricula = db.listar_matriculas_aluno(aluno)[0]['id']
        with self.assertRaises(ErroNegocio):
            db.definir_resultado_manual(matricula, 'aprovado', '')
        calculo = db.definir_resultado_manual(matricula, 'aprovado', 'Decisão do conselho de classe')
        self.assertEqual((calculo['resultado'], calculo['resultado_calculado'], calculo['manual']), ('aprovado', 'reprovado', True))
        db.encerrar_ano_letivo(self.ano2027)
        novo = db.criar_ano_letivo(2028)
        db.copiar_turmas(novo, self.ano2027)
        self.assertEqual(db.rematricular(aluno, novo)['serie_nome'], '2º Ano A')

    def test_pendencias_bloqueiam_encerramento_ate_decisao(self):
        db = self.db
        aluno = self.aluno('Eva', '1º Ano A')
        self.lancar(aluno, 8, disciplinas=('Matemática',))  # falta Português
        with self.assertRaises(ErroPendencias) as ctx:
            db.encerrar_ano_letivo(self.ano2027)
        self.assertIn('Português', ctx.exception.pendencias[0]['pendencias'][0])
        self.assertEqual(db.obter_ano_letivo(self.ano2027)['status'], 'ativo')  # nada foi alterado

        db.encerrar_ano_letivo(self.ano2027, forcar=True)
        self.assertEqual(db.obter_ano_letivo(self.ano2027)['status'], 'encerrado')
        matricula = db.listar_matriculas_aluno(aluno)[0]
        self.assertEqual(matricula['status'], 'cursando')
        novo = db.criar_ano_letivo(2028)
        db.copiar_turmas(novo, self.ano2027)
        previa = {i['aluno_id']: i for i in db.previa_rematricula(novo)}
        self.assertFalse(previa[aluno]['pode_confirmar'])
        with self.assertRaises(ErroNegocio):
            db.rematricular(aluno, novo)

        db.definir_resultado_manual(matricula['id'], 'aprovado', 'Notas entregues em papel')
        self.assertEqual(db.listar_matriculas_aluno(aluno)[0]['status'], 'aprovado')
        self.assertEqual(db.rematricular(aluno, novo)['serie_nome'], '2º Ano A')

    def test_ultimo_nivel_conclui_e_vira_egresso(self):
        db = self.db
        aluno = self.aluno('Fábio', '5º Ano A')
        self.lancar(aluno, 9, disciplinas=())  # sem grade no 5º ano: nenhuma nota → pendente
        db.registrar_nota(aluno, self.prof, 'Matemática', None, 1, '', 9.0, 9.0, None)
        for b in (2, 3, 4):
            db.registrar_nota(aluno, self.prof, 'Matemática', None, b, '', 9.0, 9.0, None)
        db.encerrar_ano_letivo(self.ano2027)
        novo = db.criar_ano_letivo(2028)
        db.copiar_turmas(novo, self.ano2027)
        previa = {i['aluno_id']: i for i in db.previa_rematricula(novo)}
        self.assertTrue(previa[aluno]['concluira'])
        self.assertTrue(db.rematricular(aluno, novo)['concluido'])
        self.assertEqual(db.listar_matriculas_aluno(aluno)[0]['status'], 'concluido')
        self.assertEqual(db.obter_aluno_por_id(aluno)['situacao'], 'egresso')
        self.assertIsNone(db.verificar_login_aluno_por_matricula(db.obter_aluno_por_id(aluno)['matricula'], 'aluno123'))
        self.assertNotIn(aluno, [a['id'] for a in db.listar_alunos()])
        self.assertIn(aluno, [a['id'] for a in db.listar_alunos(situacao=None)])
        self.assertEqual(db.listar_historicos(aluno)[0]['resultado'], 'aprovado')  # histórico fica para consulta

    def test_educacao_infantil_tem_promocao_automatica(self):
        db = self.db
        aluno = self.aluno('Gabi', 'Jardim 2 A')  # sem nenhuma nota
        db.encerrar_ano_letivo(self.ano2027)
        self.assertEqual(db.listar_matriculas_aluno(aluno)[0]['status'], 'aprovado')
        novo = db.criar_ano_letivo(2028)
        db.copiar_turmas(novo, self.ano2027)
        self.assertEqual(db.rematricular(aluno, novo)['serie_nome'], '1º Ano A')

    def test_rematricula_exige_turma_com_vaga(self):
        db = self.db
        a1, a2 = self.aluno('Hugo', '1º Ano A'), self.aluno('Iara', '1º Ano A')
        for a in (a1, a2):
            self.lancar(a, 8)
        db.encerrar_ano_letivo(self.ano2027)
        novo = db.criar_ano_letivo(2028)
        turma_nova = db.adicionar_serie('2º Ano B', ano_letivo_id=novo, nivel_id=self.niveis['2º Ano'], vagas=1)
        self.assertEqual(db.rematricular(a1, novo)['serie_id'], turma_nova)
        with self.assertRaises(ErroNegocio):
            db.rematricular(a2, novo)  # única turma do nível está lotada
        self.assertEqual(db.rematricular(a2, novo, permitir_excedente=True)['serie_id'], turma_nova)

    def test_rematricula_em_lote(self):
        db = self.db
        ids = [self.aluno(f'Aluno {i}', '1º Ano A') for i in range(3)]
        for a in ids:
            self.lancar(a, 7)
        db.encerrar_ano_letivo(self.ano2027)
        novo = db.criar_ano_letivo(2028)
        db.copiar_turmas(novo, self.ano2027)
        resultados = db.rematricular_lote(novo)
        self.assertEqual([r['ok'] for r in resultados], [True] * 3)
        self.assertEqual(db.rematricular_lote(novo), [])  # nada mais a confirmar

    def test_lancamento_bloqueado_em_ano_encerrado_ou_futuro(self):
        db = self.db
        self.assertIsNone(db.lancamento_permitido(self.t2027['1º Ano A']))
        db.encerrar_ano_letivo(self.ano2027, forcar=True)
        self.assertIn('encerrado', db.lancamento_permitido(self.t2027['1º Ano A']))
        novo = db.criar_ano_letivo(2028)
        db.copiar_turmas(novo, self.ano2027)
        self.assertIn('não foi iniciado', db.lancamento_permitido(self.turmas_do_ano(novo)['1º Ano A']))
        with self.assertRaises(ErroNegocio):
            db.adicionar_serie('Nova', ano_letivo_id=self.ano2027)  # turma em ano encerrado

    def test_transferencia_encerra_matricula_e_gera_historico_parcial(self):
        db = self.db
        aluno = self.aluno('Joana', '1º Ano A')
        self.lancar(aluno, 8, bimestres=(1, 2))
        matricula = db.listar_matriculas_aluno(aluno)[0]['id']
        self.assertTrue(db.registrar_situacao_matricula(matricula, 'transferido', 'Mudou de cidade'))
        self.assertEqual(db.obter_aluno_por_id(aluno)['situacao'], 'transferido')
        self.assertEqual(db.listar_historicos(aluno)[0]['resultado'], 'transferido')
        self.assertEqual(db.listar_matriculas_aluno(aluno)[0]['status'], 'transferido')
        with self.assertRaises(ErroNegocio):
            db.registrar_situacao_matricula(matricula, 'desistente')
        # transferido não entra na prévia nem no encerramento
        db.encerrar_ano_letivo(self.ano2027)

    def test_ano_ativo_unico_e_troca_de_turma(self):
        db = self.db
        novo = db.criar_ano_letivo(2028)
        with self.assertRaises(ErroNegocio):
            db.ativar_ano_letivo(novo)  # 2027 ainda ativo
        aluno = self.aluno('Kleber', '1º Ano A')
        db.atualizar_aluno(aluno, serie_id=self.t2027['2º Ano A'])
        self.assertEqual(db.listar_matriculas_aluno(aluno)[0]['serie_id'], self.t2027['2º Ano A'])
        db.copiar_turmas(novo, self.ano2027)
        with self.assertRaises(ErroNegocio):
            db.atualizar_aluno(aluno, serie_id=self.turmas_do_ano(novo)['2º Ano A'])  # outro ano: só por rematrícula

    def test_arquivo_morto_libera_vaga_e_restaura_matricula(self):
        db = self.db
        turma = db.adicionar_serie('Mini', ano_letivo_id=self.ano2027, nivel_id=self.niveis['1º Ano'], vagas=1)
        aluno = db.adicionar_aluno('Lia', '', '12345678901', '', '', 'aluno123', turma)['id']
        with self.assertRaises(ErroNegocio):
            db.adicionar_aluno('Max', '', '10987654321', '', '', 'aluno123', turma)
        db.excluir_aluno(aluno, 'teste')
        self.assertEqual(db.obter_serie_por_id(turma)['ocupacao'], 0)
        db.restaurar_aluno(aluno)
        self.assertEqual(db.obter_serie_por_id(turma)['ocupacao'], 1)


class TestPrazosDeLancamento(BaseAcademico):
    """Prazo por bimestre: professor só lança dentro da janela; a coordenação reabre."""

    def setUp(self):
        super().setUp()
        self.aluno_id = self.aluno('Lia', '1º Ano A')
        self.db.adicionar_disciplina_professor_serie(self.prof, self.mat, self.t2027['1º Ano A'])
        self.db.salvar_prazos(self.ano2027, [
            {'bimestre': 1, 'periodo_inicio': '2027-02-01', 'periodo_fim': '2027-04-30',
             'lancamento_inicio': '2027-02-01', 'lancamento_fim': '2027-05-10'},
            {'bimestre': 2, 'periodo_inicio': '2027-05-01', 'periodo_fim': '2027-07-15',
             'lancamento_inicio': '2027-05-01', 'lancamento_fim': '2027-07-25'}])

    def prazo(self, bimestre=None, data=None, hoje='2027-03-10', professor=None, serie=None):
        return self.db.verificar_prazo(professor or self.prof, serie or self.t2027['1º Ano A'], bimestre, data,
                                       date.fromisoformat(hoje))

    def test_janela_aberta_fechada_e_futura(self):
        self.assertIsNone(self.prazo(bimestre=1, hoje='2027-03-10'))
        self.assertIsNone(self.prazo(bimestre=1, hoje='2027-05-10'))  # último dia vale
        self.assertIn('encerrou em 10/05/2027', self.prazo(bimestre=1, hoje='2027-05-11'))
        self.assertIn('abre em 01/05/2027', self.prazo(bimestre=2, hoje='2027-03-10'))
        self.assertIsNone(self.prazo(bimestre=3, hoje='2027-12-01'))  # bimestre sem prazo cadastrado

    def test_frequencia_usa_o_bimestre_da_data(self):
        self.assertIsNone(self.prazo(data='2027-03-15', hoje='2027-05-05'))
        self.assertIn('1º bimestre', self.prazo(data='2027-03-15', hoje='2027-06-01'))
        self.assertIsNone(self.prazo(data='2027-06-10', hoje='2027-06-01'))  # 2º bimestre aberto
        self.assertIn('1º bimestre', self.prazo(data='2027-01-20', hoje='2027-06-01'))  # antes do início = 1º
        self.assertIn('2º bimestre', self.prazo(data='2027-12-01', hoje='2027-08-01'))  # depois do fim = último

    def test_reabertura_para_professor_e_turma(self):
        db = self.db
        outro = db.adicionar_professor('Outro', 'outro@teste.com', 'Senha#12345')
        db.adicionar_serie_professor(outro, self.t2027['1º Ano A'])
        fechado = dict(bimestre=1, hoje='2027-06-01')
        self.assertIn('encerrou', self.prazo(**fechado))

        reabertura = db.criar_reabertura(self.ano2027, 1, '2027-06-10', 'Faltou lançar', professor_id=self.prof,
                                         hoje=date(2027, 6, 1))
        self.assertIsNone(self.prazo(**fechado))                      # professor reaberto
        self.assertIn('encerrou', self.prazo(professor=outro, **fechado))  # outro professor continua bloqueado
        self.assertIn('encerrou', self.prazo(bimestre=1, hoje='2027-06-11'))  # reabertura expirou

        self.assertTrue(db.revogar_reabertura(reabertura))
        self.assertIn('encerrou', self.prazo(**fechado))

        db.criar_reabertura(self.ano2027, 1, '2027-06-10', 'Só esta turma', serie_id=self.t2027['1º Ano A'],
                            hoje=date(2027, 6, 1))
        self.assertIsNone(self.prazo(**fechado))
        self.assertIn('encerrou', self.prazo(serie=self.t2027['2º Ano A'], **fechado))  # reabertura só da turma
        db.criar_reabertura(self.ano2027, 1, '2027-06-10', 'Todos', hoje=date(2027, 6, 1))  # sem professor = todos
        self.assertIsNone(self.prazo(professor=outro, **fechado))

    def test_situacao_para_o_aviso_do_diario(self):
        db = self.db
        situacao = {p['bimestre']: p['situacao'] for p in db.situacao_prazos(self.t2027['1º Ano A'], self.prof, date(2027, 6, 1))}
        self.assertEqual(situacao, {1: 'fechado', 2: 'aberto'})
        db.criar_reabertura(self.ano2027, 1, '2027-06-10', 'x', professor_id=self.prof, hoje=date(2027, 6, 1))
        situacao = {p['bimestre']: p['situacao'] for p in db.situacao_prazos(self.t2027['1º Ano A'], self.prof, date(2027, 6, 1))}
        self.assertEqual(situacao[1], 'reaberto')
        antes = {p['bimestre']: p['situacao'] for p in db.situacao_prazos(self.t2027['1º Ano A'], self.prof, date(2027, 3, 1))}
        self.assertEqual(antes, {1: 'aberto', 2: 'futuro'})

    def test_validacoes_e_prazos_padrao(self):
        db = self.db
        with self.assertRaises(ErroNegocio):
            db.salvar_prazos(self.ano2027, [{'bimestre': 1, 'lancamento_inicio': '2027-05-01', 'lancamento_fim': '2027-04-01'}])
        with self.assertRaises(ErroNegocio):
            db.salvar_prazos(self.ano2027, [{'bimestre': 7}])
        with self.assertRaises(ErroNegocio):
            db.criar_reabertura(self.ano2027, 3, '2027-06-10', 'x', hoje=date(2027, 6, 1))  # bimestre sem prazo
        with self.assertRaises(ErroNegocio):
            db.criar_reabertura(self.ano2027, 1, '2027-05-01', 'x', hoje=date(2027, 6, 1))  # data no passado
        with self.assertRaises(ErroNegocio):
            db.gerar_prazos_padrao(self.ano2027)  # já existem e sem datas do ano

        novo = db.criar_ano_letivo(2028, '2028-02-01', '2028-12-15')
        itens = db.gerar_prazos_padrao(novo, dias_extra=5)
        self.assertEqual([i['bimestre'] for i in itens], [1, 2, 3, 4])
        self.assertEqual((itens[0]['periodo_inicio'], itens[3]['periodo_fim']), ('2028-02-01', '2028-12-15'))
        self.assertEqual(itens[0]['lancamento_fim'], (date.fromisoformat(itens[0]['periodo_fim']) + timedelta(days=5)).isoformat())
        self.assertTrue(all(a['periodo_fim'] < b['periodo_inicio'] for a, b in zip(itens, itens[1:])))

    def test_coordenacao_infere_o_professor_da_nota(self):
        db = self.db
        turma = self.t2027['1º Ano A']
        self.assertEqual(db.inferir_professor_nota(self.aluno_id, turma, 'Matemática', 1, self.ano2027), self.prof)
        self.assertIsNone(db.inferir_professor_nota(self.aluno_id, turma, 'Português', 1, self.ano2027))
        outro = db.adicionar_professor('Outro', 'outro@teste.com', 'Senha#12345')
        db.registrar_nota(self.aluno_id, outro, 'Português', None, 1, '', 5.0, 5.0, None)
        self.assertEqual(db.inferir_professor_nota(self.aluno_id, turma, 'Português', 1, self.ano2027), outro)  # mantém quem lançou


class TestMigracaoDeBancoAntigo(unittest.TestCase):
    def test_converte_dados_existentes(self):
        arquivo = os.path.join(tempfile.mkdtemp(), 'legado.db')
        conn = sqlite3.connect(arquivo)
        conn.executescript('''
            CREATE TABLE series (id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL, ano INTEGER NOT NULL,
                                 descricao TEXT, data_cadastro DATETIME DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE alunos (id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL, email TEXT,
                matricula TEXT UNIQUE NOT NULL, cpf TEXT UNIQUE, cpf_responsavel TEXT, endereco TEXT, senha TEXT,
                serie_id INTEGER NOT NULL, data_nascimento DATE, responsavel TEXT, telefone TEXT,
                data_cadastro DATETIME DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE notas (id INTEGER PRIMARY KEY AUTOINCREMENT, aluno_id INTEGER NOT NULL,
                professor_id INTEGER NOT NULL, disciplina TEXT NOT NULL, nota REAL, bimestre INTEGER NOT NULL,
                data_registro DATETIME DEFAULT CURRENT_TIMESTAMP, observacao TEXT);
            CREATE TABLE disciplinas (id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT UNIQUE NOT NULL,
                descricao TEXT, data_cadastro DATETIME DEFAULT CURRENT_TIMESTAMP);
            INSERT INTO series (nome, ano) VALUES ('1º Ano B', 2026), ('Jardim 1', 2026), ('Turma Especial', 2026);
            INSERT INTO alunos (nome, matricula, cpf, serie_id, responsavel, cpf_responsavel, telefone)
                VALUES ('Antigo', 'AAA11111/2026', '1', 1, 'Mãe Antiga', '111.222.333-44', '8199');
            INSERT INTO disciplinas (nome) VALUES ('Ciências');
            INSERT INTO notas (aluno_id, professor_id, disciplina, nota, bimestre) VALUES (1, 1, 'Ciências', 7, 1);
        ''')
        conn.commit()
        conn.close()

        db = BancoDados(arquivo, database_url='')
        anos = db.listar_anos_letivos()
        self.assertEqual([(a['ano'], a['status'], a['total_turmas']) for a in anos], [(2026, 'ativo', 3)])
        turmas = {t['nome']: t['nivel_nome'] for t in db.listar_series()}
        self.assertEqual(turmas, {'1º Ano B': '1º Ano', 'Jardim 1': 'Jardim 1', 'Turma Especial': None})
        matricula = db.listar_matriculas_aluno(1)[0]
        self.assertEqual((matricula['ano'], matricula['status'], matricula['nivel_nome']), (2026, 'cursando', '1º Ano'))
        self.assertEqual(db.obter_aluno_por_id(1)['situacao'], 'ativo')
        nota = db.obter_notas_aluno(1)[0]
        self.assertEqual((nota['ano_letivo_id'], nota['disciplina_id']), (anos[0]['id'], 1))
        responsavel = db.listar_responsaveis_aluno(1)[0]
        self.assertEqual((responsavel['nome'], responsavel['cpf'], responsavel['principal']), ('Mãe Antiga', '111.222.333-44', True))
        BancoDados(arquivo, database_url='')  # reabrir não repete a migração
        self.assertEqual(len(db.listar_matriculas_aluno(1)), 1)


if __name__ == '__main__':
    unittest.main()
