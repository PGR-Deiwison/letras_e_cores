"""
Estrutura acadêmica: anos letivos, níveis (Jardim 1 … 5º Ano), grade curricular,
matrículas, resultado final, rematrícula com promoção automática, responsáveis e
histórico escolar (inclusive retroativo).

Conceitos:
- Nível: etapa de ensino com ordem de progressão (a escola pode acrescentar 6º Ano etc.).
- Ano letivo: período (2027, 2028…) com status planejado → ativo → encerrado.
- Turma (tabela "series"): um nível dentro de um ano letivo, com turno, sala e vagas.
- Matrícula: vínculo aluno × ano letivo × turma; guarda o resultado do ano.
"""

import re
import unicodedata
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

import config
from calendario import eh_dia_util
from comum import ERROS_INTEGRIDADE, ErroNegocio, ErroPendencias, nulo

STATUS_ANO = ('planejado', 'ativo', 'encerrado')
RESULTADOS = ('aprovado', 'reprovado')
TURNOS = ('manha', 'tarde', 'integral')
PARENTESCOS = ('mae', 'pai', 'avo', 'tio', 'responsavel_legal', 'outro')

NIVEIS_PADRAO = [('Jardim 1', 1, True), ('Jardim 2', 2, True), ('1º Ano', 3, False), ('2º Ano', 4, False),
                 ('3º Ano', 5, False), ('4º Ano', 6, False), ('5º Ano', 7, False)]

# Tabelas novas (preenchidas com {PK}/{TS}/{TRUE} conforme o banco)
TABELAS_ACADEMICO = [
    '''CREATE TABLE IF NOT EXISTS schema_migrations (
        versao INTEGER PRIMARY KEY,
        nome TEXT NOT NULL,
        aplicada_em {TS} DEFAULT CURRENT_TIMESTAMP
    )''',
    '''CREATE TABLE IF NOT EXISTS anos_letivos (
        id {PK},
        ano INTEGER UNIQUE NOT NULL,
        data_inicio DATE,
        data_fim DATE,
        status TEXT NOT NULL DEFAULT 'planejado',
        data_cadastro {TS} DEFAULT CURRENT_TIMESTAMP
    )''',
    '''CREATE TABLE IF NOT EXISTS niveis (
        id {PK},
        nome TEXT UNIQUE NOT NULL,
        ordem INTEGER NOT NULL,
        promocao_automatica BOOLEAN DEFAULT {FALSE},
        ativo BOOLEAN DEFAULT {TRUE}
    )''',
    '''CREATE TABLE IF NOT EXISTS grade_curricular (
        id {PK},
        nivel_id INTEGER NOT NULL REFERENCES niveis(id),
        disciplina_id INTEGER NOT NULL REFERENCES disciplinas(id),
        carga_horaria INTEGER,
        UNIQUE(nivel_id, disciplina_id)
    )''',
    # Sem FK em aluno_id: o aluno pode ir ao arquivo morto sem perder o histórico
    '''CREATE TABLE IF NOT EXISTS matriculas (
        id {PK},
        aluno_id INTEGER NOT NULL,
        ano_letivo_id INTEGER NOT NULL REFERENCES anos_letivos(id),
        serie_id INTEGER NOT NULL REFERENCES series(id),
        nivel_id INTEGER,
        tipo TEXT NOT NULL DEFAULT 'matricula',
        status TEXT NOT NULL DEFAULT 'cursando',
        resultado TEXT,
        resultado_manual TEXT,
        resultado_motivo TEXT,
        media_geral REAL,
        frequencia_percentual REAL,
        data_matricula DATE,
        data_encerramento DATE,
        observacao TEXT,
        UNIQUE(aluno_id, ano_letivo_id)
    )''',
    '''CREATE TABLE IF NOT EXISTS responsaveis (
        id {PK},
        nome TEXT NOT NULL,
        cpf TEXT UNIQUE,
        telefone TEXT,
        telefone2 TEXT,
        email TEXT,
        endereco TEXT,
        profissao TEXT,
        data_cadastro {TS} DEFAULT CURRENT_TIMESTAMP
    )''',
    '''CREATE TABLE IF NOT EXISTS aluno_responsaveis (
        id {PK},
        aluno_id INTEGER NOT NULL,
        responsavel_id INTEGER NOT NULL REFERENCES responsaveis(id),
        parentesco TEXT,
        principal BOOLEAN DEFAULT {FALSE},
        financeiro BOOLEAN DEFAULT {FALSE},
        UNIQUE(aluno_id, responsavel_id)
    )''',
    '''CREATE TABLE IF NOT EXISTS historico_escolar (
        id {PK},
        aluno_id INTEGER NOT NULL,
        ano INTEGER NOT NULL,
        nivel_id INTEGER,
        serie_nome TEXT NOT NULL,
        escola TEXT,
        cidade_uf TEXT,
        origem TEXT NOT NULL DEFAULT 'retroativo',
        matricula_id INTEGER,
        resultado TEXT,
        media_geral REAL,
        frequencia_percentual REAL,
        dias_letivos INTEGER,
        faltas INTEGER,
        carga_horaria_total INTEGER,
        observacao TEXT,
        data_registro {TS} DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(aluno_id, ano)
    )''',
    '''CREATE TABLE IF NOT EXISTS historico_disciplinas (
        id {PK},
        historico_id INTEGER NOT NULL REFERENCES historico_escolar(id),
        disciplina TEXT NOT NULL,
        b1 REAL,
        b2 REAL,
        b3 REAL,
        b4 REAL,
        media_final REAL,
        faltas INTEGER,
        carga_horaria INTEGER
    )''',
    # Janela em que o professor pode lançar notas, faltas e atividades de cada bimestre
    '''CREATE TABLE IF NOT EXISTS prazos_lancamento (
        id {PK},
        ano_letivo_id INTEGER NOT NULL REFERENCES anos_letivos(id),
        bimestre INTEGER NOT NULL,
        periodo_inicio DATE,
        periodo_fim DATE,
        lancamento_inicio DATE,
        lancamento_fim DATE,
        UNIQUE(ano_letivo_id, bimestre)
    )''',
    # Reabertura do prazo pela coordenação (para todos, ou para um professor/turma)
    '''CREATE TABLE IF NOT EXISTS reaberturas_prazo (
        id {PK},
        ano_letivo_id INTEGER NOT NULL REFERENCES anos_letivos(id),
        bimestre INTEGER NOT NULL,
        professor_id INTEGER,
        serie_id INTEGER,
        ate DATE NOT NULL,
        motivo TEXT,
        criado_por TEXT,
        criado_em {TS} DEFAULT CURRENT_TIMESTAMP,
        revogada BOOLEAN DEFAULT {FALSE}
    )''',
]

COLUNAS_ACADEMICO = {
    'series': {'ano_letivo_id': 'INTEGER', 'nivel_id': 'INTEGER', 'turno': 'TEXT', 'sala': 'TEXT',
               'vagas': 'INTEGER'},
    'alunos': {'situacao': "TEXT DEFAULT 'ativo'", 'naturalidade': 'TEXT'},
    'alunos_mortos': {'situacao': 'TEXT', 'naturalidade': 'TEXT'},
    'notas': {'ano_letivo_id': 'INTEGER', 'disciplina_id': 'INTEGER'},
    'notas_mortas': {'ano_letivo_id': 'INTEGER', 'disciplina_id': 'INTEGER'},
    'atividades': {'hora_inicio': 'TEXT', 'hora_fim': 'TEXT', 'tipo': 'TEXT'},
}

INDICES_ACADEMICO = [
    'CREATE INDEX IF NOT EXISTS idx_matriculas_aluno ON matriculas(aluno_id)',
    'CREATE INDEX IF NOT EXISTS idx_matriculas_serie ON matriculas(serie_id)',
    'CREATE INDEX IF NOT EXISTS idx_matriculas_ano ON matriculas(ano_letivo_id)',
    'CREATE INDEX IF NOT EXISTS idx_series_ano ON series(ano_letivo_id)',
    'CREATE INDEX IF NOT EXISTS idx_notas_ano ON notas(ano_letivo_id)',
    'CREATE INDEX IF NOT EXISTS idx_historico_aluno ON historico_escolar(aluno_id)',
]


def _chave_nome(texto: str) -> str:
    """Normaliza nomes ("1º Ano B" → "1o ano b") para comparar turma com nível."""
    texto = (texto or '').replace('°', 'º')
    texto = unicodedata.normalize('NFKD', texto).encode('ascii', 'ignore').decode()
    return re.sub(r'\s+', ' ', texto.lower()).strip()


def _media(valores: List[Optional[float]]) -> Optional[float]:
    presentes = [v for v in valores if v is not None]
    return round(sum(presentes) / len(presentes), 2) if presentes else None


class AcademicoMixin:
    """Métodos acadêmicos de BancoDados (usa transacao/consultar/um/executar)."""

    # ===== MIGRAÇÕES VERSIONADAS =====

    def _executar_migracoes(self, t):
        aplicadas = {r['versao'] for r in t.consultar('SELECT versao FROM schema_migrations')}
        migracoes = [(1, 'estrutura_base', None),
                     (2, 'ano_letivo_matriculas_historico', self._migrar_estrutura_academica)]
        for versao, nome, funcao in migracoes:
            if versao in aplicadas:
                continue
            if funcao:
                funcao(t)
            t.executar('INSERT INTO schema_migrations (versao, nome) VALUES (?, ?)', (versao, nome))

    def _migrar_estrutura_academica(self, t):
        """Converte dados existentes (turmas com 'ano' = ano letivo) para a nova estrutura."""
        if not t.um('SELECT id FROM niveis'):
            for nome, ordem, automatica in NIVEIS_PADRAO:
                t.executar('INSERT INTO niveis (nome, ordem, promocao_automatica) VALUES (?, ?, ?)',
                           (nome, ordem, automatica))

        anos = sorted({r['ano'] for r in t.consultar('SELECT DISTINCT ano FROM series')})
        for ano in anos:
            if not t.um('SELECT id FROM anos_letivos WHERE ano = ?', (ano,)):
                status = 'ativo' if ano == anos[-1] else 'encerrado'
                t.executar('INSERT INTO anos_letivos (ano, status) VALUES (?, ?)', (ano, status))
        for ano in t.consultar('SELECT id, ano FROM anos_letivos'):
            t.executar('UPDATE series SET ano_letivo_id = ? WHERE ano = ? AND ano_letivo_id IS NULL',
                       (ano['id'], ano['ano']))

        niveis = [(_chave_nome(n['nome']), n['id']) for n in t.consultar('SELECT id, nome FROM niveis')]
        for serie in t.consultar('SELECT id, nome FROM series WHERE nivel_id IS NULL'):
            chave = _chave_nome(serie['nome'])
            for chave_nivel, nivel_id in sorted(niveis, key=lambda x: -len(x[0])):
                if chave.startswith(chave_nivel):
                    t.executar('UPDATE series SET nivel_id = ? WHERE id = ?', (nivel_id, serie['id']))
                    break

        for aluno in t.consultar('SELECT a.id, a.serie_id, a.data_cadastro FROM alunos a'):
            serie = t.um('SELECT ano_letivo_id, nivel_id FROM series WHERE id = ?', (aluno['serie_id'],))
            if not serie or not serie['ano_letivo_id']:
                continue
            if not t.um('SELECT id FROM matriculas WHERE aluno_id = ? AND ano_letivo_id = ?',
                        (aluno['id'], serie['ano_letivo_id'])):
                t.executar('''INSERT INTO matriculas (aluno_id, ano_letivo_id, serie_id, nivel_id, tipo,
                              status, data_matricula) VALUES (?, ?, ?, ?, 'matricula', 'cursando', ?)''',
                           (aluno['id'], serie['ano_letivo_id'], aluno['serie_id'], serie['nivel_id'],
                            (aluno['data_cadastro'] or '')[:10] or None))
            t.executar('UPDATE notas SET ano_letivo_id = ? WHERE aluno_id = ? AND ano_letivo_id IS NULL',
                       (serie['ano_letivo_id'], aluno['id']))

        for disc in t.consultar('SELECT id, nome FROM disciplinas'):
            t.executar('UPDATE notas SET disciplina_id = ? WHERE disciplina = ? AND disciplina_id IS NULL',
                       (disc['id'], disc['nome']))

        for aluno in t.consultar("SELECT id, responsavel, cpf_responsavel, telefone FROM alunos "
                                 "WHERE responsavel IS NOT NULL AND responsavel != ''"):
            if not t.um('SELECT id FROM aluno_responsaveis WHERE aluno_id = ?', (aluno['id'],)):
                self._vincular_responsavel(t, aluno['id'], {
                    'nome': aluno['responsavel'], 'cpf': aluno['cpf_responsavel'],
                    'telefone': aluno['telefone']}, 'responsavel_legal', True, True, sincronizar=False)

    # ===== ANOS LETIVOS =====

    def listar_anos_letivos(self) -> List[Dict]:
        return self.consultar(
            '''SELECT al.*,
                      (SELECT COUNT(*) FROM series s WHERE s.ano_letivo_id = al.id) AS total_turmas,
                      (SELECT COUNT(*) FROM matriculas m WHERE m.ano_letivo_id = al.id
                        AND m.status = 'cursando') AS total_matriculas_ativas
               FROM anos_letivos al ORDER BY al.ano DESC''')

    def obter_ano_letivo(self, ano_letivo_id: int) -> Optional[Dict]:
        return self.um('SELECT * FROM anos_letivos WHERE id = ?', (ano_letivo_id,))

    def ano_letivo_ativo(self) -> Optional[Dict]:
        return self.um("SELECT * FROM anos_letivos WHERE status = 'ativo'")

    @staticmethod
    def intervalo_ano_letivo(ano: Dict) -> tuple:
        return (ano.get('data_inicio') or f"{ano['ano']}-01-01", ano.get('data_fim') or f"{ano['ano']}-12-31")

    def criar_ano_letivo(self, ano: int, data_inicio: Optional[str] = None,
                         data_fim: Optional[str] = None) -> int:
        if data_inicio and data_fim and data_inicio > data_fim:
            raise ErroNegocio('A data de início deve ser anterior à data de fim')
        try:
            with self.transacao() as t:
                return t.inserir('INSERT INTO anos_letivos (ano, data_inicio, data_fim, status) '
                                 "VALUES (?, ?, ?, 'planejado')", (ano, nulo(data_inicio), nulo(data_fim)))
        except ERROS_INTEGRIDADE:
            raise ErroNegocio(f'O ano letivo {ano} já está cadastrado')

    def atualizar_ano_letivo(self, ano_letivo_id: int, data_inicio=None, data_fim=None) -> bool:
        atual = self.obter_ano_letivo(ano_letivo_id)
        if not atual:
            return False
        inicio = nulo(data_inicio) if data_inicio is not None else atual['data_inicio']
        fim = nulo(data_fim) if data_fim is not None else atual['data_fim']
        if inicio and fim and inicio > fim:
            raise ErroNegocio('A data de início deve ser anterior à data de fim')
        return self.executar('UPDATE anos_letivos SET data_inicio = ?, data_fim = ? WHERE id = ?',
                             (inicio, fim, ano_letivo_id)) > 0

    def ativar_ano_letivo(self, ano_letivo_id: int) -> bool:
        with self.transacao() as t:
            ano = t.um('SELECT * FROM anos_letivos WHERE id = ?', (ano_letivo_id,))
            if not ano:
                return False
            if ano['status'] != 'planejado':
                raise ErroNegocio('Só é possível ativar um ano letivo planejado')
            outro = t.um("SELECT ano FROM anos_letivos WHERE status = 'ativo'")
            if outro:
                raise ErroNegocio(f"O ano letivo {outro['ano']} ainda está ativo: encerre-o antes de ativar este")
            return t.executar("UPDATE anos_letivos SET status = 'ativo' WHERE id = ?", (ano_letivo_id,)) > 0

    def _garantir_ano_letivo(self, t, ano: int) -> int:
        existente = t.um('SELECT id FROM anos_letivos WHERE ano = ?', (ano,))
        if existente:
            return existente['id']
        status = 'planejado' if t.um("SELECT id FROM anos_letivos WHERE status = 'ativo'") else 'ativo'
        return t.inserir('INSERT INTO anos_letivos (ano, status) VALUES (?, ?)', (ano, status))

    def lancamento_permitido(self, serie_id: int) -> Optional[str]:
        """None se a turma aceita lançamentos; senão, a mensagem do bloqueio."""
        ano = self.um('SELECT al.status, al.ano FROM series s JOIN anos_letivos al '
                      'ON s.ano_letivo_id = al.id WHERE s.id = ?', (serie_id,))
        if not ano:
            return None
        if ano['status'] == 'encerrado':
            return f"O ano letivo {ano['ano']} está encerrado"
        if ano['status'] == 'planejado':
            return f"O ano letivo {ano['ano']} ainda não foi iniciado"
        return None

    def copiar_turmas(self, destino_id: int, origem_id: int, copiar_professores: bool = True) -> Dict:
        """Cria no ano de destino as turmas do ano de origem (e, opcionalmente, os professores)."""
        with self.transacao() as t:
            destino = t.um('SELECT * FROM anos_letivos WHERE id = ?', (destino_id,))
            origem = t.um('SELECT * FROM anos_letivos WHERE id = ?', (origem_id,))
            if not destino or not origem:
                raise ErroNegocio('Ano letivo não encontrado')
            if destino['status'] == 'encerrado' or destino_id == origem_id:
                raise ErroNegocio('Ano letivo de destino inválido')
            criadas, ignoradas = 0, 0
            for turma in t.consultar('SELECT * FROM series WHERE ano_letivo_id = ? ORDER BY nome', (origem_id,)):
                if t.um('SELECT id FROM series WHERE ano_letivo_id = ? AND nome = ?', (destino_id, turma['nome'])):
                    ignoradas += 1
                    continue
                novo = t.inserir(
                    'INSERT INTO series (nome, ano, descricao, ano_letivo_id, nivel_id, turno, sala, vagas) '
                    'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                    (turma['nome'], destino['ano'], turma['descricao'], destino_id, turma['nivel_id'],
                     turma['turno'], turma['sala'], turma['vagas']))
                criadas += 1
                if copiar_professores:
                    for v in t.consultar('SELECT professor_id FROM professor_serie WHERE serie_id = ?', (turma['id'],)):
                        t.executar('INSERT INTO professor_serie (professor_id, serie_id) VALUES (?, ?)',
                                   (v['professor_id'], novo))
                    for v in t.consultar('SELECT professor_id, disciplina_id FROM professor_disciplina_serie '
                                         'WHERE serie_id = ?', (turma['id'],)):
                        t.executar('INSERT INTO professor_disciplina_serie (professor_id, disciplina_id, serie_id) '
                                   'VALUES (?, ?, ?)', (v['professor_id'], v['disciplina_id'], novo))
            return {'criadas': criadas, 'ignoradas': ignoradas}

    # ===== NÍVEIS E GRADE CURRICULAR =====

    def listar_niveis(self) -> List[Dict]:
        return self.consultar('SELECT * FROM niveis ORDER BY ordem, nome')

    def criar_nivel(self, nome: str, ordem: int, promocao_automatica: bool = False) -> int:
        try:
            with self.transacao() as t:
                return t.inserir('INSERT INTO niveis (nome, ordem, promocao_automatica) VALUES (?, ?, ?)',
                                 (nome, ordem, bool(promocao_automatica)))
        except ERROS_INTEGRIDADE:
            raise ErroNegocio('Já existe um nível com esse nome')

    def atualizar_nivel(self, nivel_id: int, nome=None, ordem=None, ativo=None, promocao_automatica=None) -> bool:
        campos, valores = [], []
        for coluna, valor in (('nome', nome), ('ordem', ordem), ('ativo', ativo),
                              ('promocao_automatica', promocao_automatica)):
            if valor is not None:
                campos.append(f'{coluna} = ?')
                valores.append(bool(valor) if coluna in ('ativo', 'promocao_automatica') else valor)
        if not campos:
            return False
        try:
            return self.executar(f"UPDATE niveis SET {', '.join(campos)} WHERE id = ?",
                                 tuple(valores) + (nivel_id,)) > 0
        except ERROS_INTEGRIDADE:
            raise ErroNegocio('Já existe um nível com esse nome')

    def obter_grade(self, nivel_id: int) -> List[Dict]:
        return self.consultar(
            '''SELECT d.id AS disciplina_id, d.nome, g.carga_horaria FROM grade_curricular g
               JOIN disciplinas d ON d.id = g.disciplina_id WHERE g.nivel_id = ? ORDER BY d.nome''', (nivel_id,))

    def definir_grade(self, nivel_id: int, itens: List[Dict]) -> int:
        with self.transacao() as t:
            if not t.um('SELECT id FROM niveis WHERE id = ?', (nivel_id,)):
                raise ErroNegocio('Nível não encontrado')
            t.executar('DELETE FROM grade_curricular WHERE nivel_id = ?', (nivel_id,))
            vistos = set()
            for item in itens:
                disciplina_id = item['disciplina_id']
                if disciplina_id in vistos:
                    continue
                if not t.um('SELECT id FROM disciplinas WHERE id = ?', (disciplina_id,)):
                    raise ErroNegocio(f'Disciplina {disciplina_id} não encontrada')
                vistos.add(disciplina_id)
                t.executar('INSERT INTO grade_curricular (nivel_id, disciplina_id, carga_horaria) VALUES (?, ?, ?)',
                           (nivel_id, disciplina_id, item.get('carga_horaria')))
            return len(vistos)

    def _proximo_nivel(self, t, nivel_id: int) -> Optional[Dict]:
        atual = t.um('SELECT ordem FROM niveis WHERE id = ?', (nivel_id,))
        if not atual:
            return None
        return t.um('SELECT * FROM niveis WHERE ordem > ? AND ativo = ? ORDER BY ordem LIMIT 1',
                    (atual['ordem'], True))

    # ===== MATRÍCULAS =====

    def _ocupacao(self, t, serie_id: int) -> int:
        return t.um("SELECT COUNT(*) AS total FROM matriculas WHERE serie_id = ? AND status = 'cursando'",
                    (serie_id,))['total']

    def _verificar_vaga(self, t, serie: Dict, permitir_excedente: bool):
        if serie.get('vagas') and not permitir_excedente and self._ocupacao(t, serie['id']) >= serie['vagas']:
            raise ErroNegocio(f"A turma {serie['nome']} está lotada ({serie['vagas']} vagas)")

    def _criar_matricula(self, t, aluno_id: int, serie: Dict, tipo: str = 'matricula',
                         permitir_excedente: bool = False) -> int:
        if not serie.get('ano_letivo_id'):
            raise ErroNegocio('A turma não está vinculada a um ano letivo')
        ano = t.um('SELECT status, ano FROM anos_letivos WHERE id = ?', (serie['ano_letivo_id'],))
        if ano['status'] == 'encerrado':
            raise ErroNegocio(f"O ano letivo {ano['ano']} está encerrado")
        if t.um('SELECT id FROM matriculas WHERE aluno_id = ? AND ano_letivo_id = ?',
                (aluno_id, serie['ano_letivo_id'])):
            raise ErroNegocio(f"O aluno já possui matrícula em {ano['ano']}")
        self._verificar_vaga(t, serie, permitir_excedente)
        return t.inserir(
            '''INSERT INTO matriculas (aluno_id, ano_letivo_id, serie_id, nivel_id, tipo, status, data_matricula)
               VALUES (?, ?, ?, ?, ?, 'cursando', ?)''',
            (aluno_id, serie['ano_letivo_id'], serie['id'], serie.get('nivel_id'), tipo,
             datetime.now().strftime('%Y-%m-%d')))

    def listar_matriculas_aluno(self, aluno_id: int) -> List[Dict]:
        return self.consultar(
            '''SELECT m.*, al.ano, s.nome AS serie_nome, n.nome AS nivel_nome FROM matriculas m
               JOIN anos_letivos al ON al.id = m.ano_letivo_id
               LEFT JOIN series s ON s.id = m.serie_id LEFT JOIN niveis n ON n.id = m.nivel_id
               WHERE m.aluno_id = ? ORDER BY al.ano''', (aluno_id,))

    def _mudar_turma_matricula(self, t, aluno_id: int, serie: Dict, permitir_excedente: bool = False):
        """Troca de turma dentro do mesmo ano letivo (mantém a matrícula)."""
        atual = t.um("SELECT m.* FROM matriculas m JOIN anos_letivos al ON al.id = m.ano_letivo_id "
                     "WHERE m.aluno_id = ? AND m.status = 'cursando' ORDER BY al.ano DESC", (aluno_id,))
        if not atual:
            self._criar_matricula(t, aluno_id, serie, 'matricula', permitir_excedente)
            return
        if atual['serie_id'] == serie['id']:
            return
        if atual['ano_letivo_id'] != serie.get('ano_letivo_id'):
            raise ErroNegocio('Para mudar de ano letivo use a rematrícula')
        self._verificar_vaga(t, serie, permitir_excedente)
        t.executar('UPDATE matriculas SET serie_id = ?, nivel_id = ? WHERE id = ?',
                   (serie['id'], serie.get('nivel_id'), atual['id']))

    # ===== RESULTADO DO ANO =====

    def _calcular(self, t, matricula: Dict) -> Dict[str, Any]:
        """Calcula médias, frequência e resultado (aprovado/reprovado/pendente) de uma matrícula."""
        ano = t.um('SELECT * FROM anos_letivos WHERE id = ?', (matricula['ano_letivo_id'],))
        nivel = t.um('SELECT * FROM niveis WHERE id = ?', (matricula['nivel_id'],)) if matricula['nivel_id'] else None
        aluno_id = matricula['aluno_id']

        por_disciplina: Dict[str, Dict[int, Optional[float]]] = {}
        nomes: Dict[str, str] = {}
        if nivel:
            for item in t.consultar('SELECT d.nome FROM grade_curricular g JOIN disciplinas d '
                                    'ON d.id = g.disciplina_id WHERE g.nivel_id = ?', (nivel['id'],)):
                nomes[item['nome'].casefold()] = item['nome']
        for nota in t.consultar('SELECT disciplina, bimestre, nota, mb FROM notas '
                                'WHERE aluno_id = ? AND ano_letivo_id = ?', (aluno_id, ano['id'])):
            chave = nota['disciplina'].casefold()
            nomes.setdefault(chave, nota['disciplina'])
            valor = nota['mb'] if nota['mb'] is not None else nota['nota']
            por_disciplina.setdefault(chave, {})[nota['bimestre']] = valor

        disciplinas, pendencias = [], []
        for chave in sorted(nomes, key=lambda c: nomes[c]):
            bim = {b: por_disciplina.get(chave, {}).get(b) for b in (1, 2, 3, 4)}
            faltando = [b for b, v in bim.items() if v is None]
            if faltando:
                pendencias.append(f"{nomes[chave]}: falta nota no(s) bimestre(s) {', '.join(map(str, faltando))}")
            disciplinas.append({
                'disciplina': nomes[chave], 'b1': bim[1], 'b2': bim[2], 'b3': bim[3], 'b4': bim[4],
                'media_final': None if faltando else _media(list(bim.values())),
                'media_parcial': _media(list(bim.values()))})

        inicio, fim = self.intervalo_ano_letivo(ano)
        total_dias = presentes = 0
        for f in t.consultar('SELECT data, presente, observacao FROM frequencia '
                             'WHERE aluno_id = ? AND data BETWEEN ? AND ?', (aluno_id, inicio, fim)):
            obs = f['observacao'] or ''
            if 'SEM_AULA' in obs or 'FERIADO' in obs or not eh_dia_util(f['data']):
                continue
            total_dias += 1
            presentes += 1 if f['presente'] else 0
        frequencia = round(presentes / total_dias * 100, 1) if total_dias else None

        medias = [d['media_final'] for d in disciplinas if d['media_final'] is not None]
        media_geral = _media(medias) if len(medias) == len(disciplinas) else None
        motivos = []
        automatica = bool(nivel and nivel['promocao_automatica'])
        if automatica:
            calculado = 'aprovado'
        elif not disciplinas:
            calculado = 'pendente'
            pendencias.append('Nenhuma nota lançada neste ano letivo')
        elif pendencias:
            calculado = 'pendente'
        else:
            baixas = [d['disciplina'] for d in disciplinas if d['media_final'] < config.MEDIA_APROVACAO]
            if baixas:
                motivos.append(f"Média abaixo de {config.MEDIA_APROVACAO:g} em: {', '.join(baixas)}")
            if frequencia is not None and frequencia < config.FREQUENCIA_MINIMA_APROVACAO:
                motivos.append(f"Frequência {frequencia}% abaixo do mínimo de {config.FREQUENCIA_MINIMA_APROVACAO}%")
            calculado = 'reprovado' if motivos else 'aprovado'

        manual = matricula.get('resultado_manual')
        return {
            'matricula_id': matricula['id'], 'aluno_id': aluno_id, 'ano': ano['ano'],
            'resultado_calculado': calculado, 'resultado': manual or calculado, 'manual': bool(manual),
            'motivo_manual': matricula.get('resultado_motivo'), 'media_geral': media_geral,
            'frequencia_percentual': frequencia, 'dias_letivos': total_dias, 'faltas': total_dias - presentes,
            'disciplinas': disciplinas, 'pendencias': [] if manual else pendencias, 'motivos': motivos,
            'promocao_automatica': automatica}

    def listar_resultados_ano(self, ano_letivo_id: int) -> List[Dict]:
        with self.transacao() as t:
            matriculas = t.consultar(
                '''SELECT m.*, a.nome AS aluno_nome, a.matricula AS aluno_matricula, s.nome AS serie_nome,
                          n.nome AS nivel_nome
                   FROM matriculas m JOIN alunos a ON a.id = m.aluno_id
                   LEFT JOIN series s ON s.id = m.serie_id LEFT JOIN niveis n ON n.id = m.nivel_id
                   WHERE m.ano_letivo_id = ? AND m.status != 'transferido' AND m.status != 'desistente'
                   ORDER BY s.nome, a.nome''', (ano_letivo_id,))
            resultados = []
            for m in matriculas:
                calculo = self._calcular(t, m)
                calculo.update({'aluno_nome': m['aluno_nome'], 'aluno_matricula': m['aluno_matricula'],
                                'serie_nome': m['serie_nome'], 'nivel_nome': m['nivel_nome'],
                                'status': m['status']})
                resultados.append(calculo)
            return resultados

    def _finalizar_matricula(self, t, matricula: Dict, calculo: Dict, situacao: Optional[str] = None):
        """Fecha a matrícula e grava o histórico escolar do ano (cópia imutável do boletim)."""
        resultado = situacao or calculo['resultado']
        t.executar(
            '''UPDATE matriculas SET status = ?, resultado = ?, media_geral = ?, frequencia_percentual = ?,
               data_encerramento = ? WHERE id = ?''',
            (resultado, resultado if resultado in RESULTADOS else None, calculo['media_geral'],
             calculo['frequencia_percentual'], datetime.now().strftime('%Y-%m-%d'), matricula['id']))
        self._gravar_historico_sistema(t, matricula, calculo, resultado)

    def _gravar_historico_sistema(self, t, matricula: Dict, calculo: Dict, resultado: str):
        serie = t.um('SELECT nome FROM series WHERE id = ?', (matricula['serie_id'],))
        nivel = t.um('SELECT nome FROM niveis WHERE id = ?', (matricula['nivel_id'],)) if matricula['nivel_id'] else None
        dados = {
            'nivel_id': matricula['nivel_id'], 'serie_nome': (nivel or serie or {}).get('nome', ''),
            'escola': config.ESCOLA_NOME, 'cidade_uf': config.ESCOLA_CIDADE_UF, 'origem': 'sistema',
            'matricula_id': matricula['id'], 'resultado': resultado, 'media_geral': calculo['media_geral'],
            'frequencia_percentual': calculo['frequencia_percentual'], 'dias_letivos': calculo['dias_letivos'],
            'faltas': calculo['faltas']}
        existente = t.um('SELECT id, origem FROM historico_escolar WHERE aluno_id = ? AND ano = ?',
                         (matricula['aluno_id'], calculo['ano']))
        if existente:
            t.executar('DELETE FROM historico_disciplinas WHERE historico_id = ?', (existente['id'],))
            campos = ', '.join(f'{c} = ?' for c in dados)
            t.executar(f'UPDATE historico_escolar SET {campos} WHERE id = ?',
                       tuple(dados.values()) + (existente['id'],))
            historico_id = existente['id']
        else:
            colunas = ', '.join(dados)
            historico_id = t.inserir(
                f"INSERT INTO historico_escolar (aluno_id, ano, {colunas}) VALUES (?, ?, {', '.join('?' * len(dados))})",
                (matricula['aluno_id'], calculo['ano']) + tuple(dados.values()))
        for d in calculo['disciplinas']:
            t.executar('INSERT INTO historico_disciplinas (historico_id, disciplina, b1, b2, b3, b4, media_final) '
                       'VALUES (?, ?, ?, ?, ?, ?, ?)',
                       (historico_id, d['disciplina'], d['b1'], d['b2'], d['b3'], d['b4'], d['media_final']))

    def definir_resultado_manual(self, matricula_id: int, resultado: str, motivo: str) -> Dict:
        """Decisão do conselho de classe: sobrepõe o resultado calculado."""
        if resultado not in RESULTADOS:
            raise ErroNegocio('Resultado inválido (use aprovado ou reprovado)')
        if not motivo:
            raise ErroNegocio('Informe o motivo da decisão')
        with self.transacao() as t:
            m = t.um('SELECT * FROM matriculas WHERE id = ?', (matricula_id,))
            if not m:
                raise ErroNegocio('Matrícula não encontrada')
            if m['status'] in ('transferido', 'desistente', 'concluido'):
                raise ErroNegocio('A matrícula já foi encerrada com outra situação')
            ano = t.um('SELECT * FROM anos_letivos WHERE id = ?', (m['ano_letivo_id'],))
            if t.um('SELECT m2.id FROM matriculas m2 JOIN anos_letivos a2 ON a2.id = m2.ano_letivo_id '
                    'WHERE m2.aluno_id = ? AND a2.ano > ?', (m['aluno_id'], ano['ano'])):
                raise ErroNegocio('O aluno já foi rematriculado: não é possível alterar o resultado')
            t.executar('UPDATE matriculas SET resultado_manual = ?, resultado_motivo = ? WHERE id = ?',
                       (resultado, motivo, matricula_id))
            m.update({'resultado_manual': resultado, 'resultado_motivo': motivo})
            calculo = self._calcular(t, m)
            if ano['status'] == 'encerrado':
                self._finalizar_matricula(t, m, calculo)
            return calculo

    def encerrar_ano_letivo(self, ano_letivo_id: int, forcar: bool = False) -> Dict:
        """Calcula o resultado de todas as matrículas e fecha o ano letivo."""
        with self.transacao() as t:
            ano = t.um('SELECT * FROM anos_letivos WHERE id = ?', (ano_letivo_id,))
            if not ano:
                raise ErroNegocio('Ano letivo não encontrado')
            if ano['status'] != 'ativo':
                raise ErroNegocio('Só é possível encerrar o ano letivo ativo')
            matriculas = t.consultar(
                "SELECT m.*, a.nome AS aluno_nome FROM matriculas m JOIN alunos a ON a.id = m.aluno_id "
                "WHERE m.ano_letivo_id = ? AND m.status = 'cursando' ORDER BY a.nome", (ano_letivo_id,))
            calculos = [(m, self._calcular(t, m)) for m in matriculas]
            pendentes = [{'matricula_id': m['id'], 'aluno_id': m['aluno_id'], 'aluno_nome': m['aluno_nome'],
                          'pendencias': c['pendencias']} for m, c in calculos if c['resultado'] == 'pendente']
            if pendentes and not forcar:
                raise ErroPendencias(
                    f'{len(pendentes)} aluno(s) com notas pendentes. Lance as notas, registre a decisão do '
                    'conselho de classe ou confirme o encerramento mesmo assim.', pendentes)
            resumo = {'aprovados': 0, 'reprovados': 0, 'pendentes': len(pendentes)}
            for m, c in calculos:
                if c['resultado'] == 'pendente':
                    continue
                self._finalizar_matricula(t, m, c)
                resumo['aprovados' if c['resultado'] == 'aprovado' else 'reprovados'] += 1
            t.executar("UPDATE anos_letivos SET status = 'encerrado' WHERE id = ?", (ano_letivo_id,))
            return resumo

    def registrar_situacao_matricula(self, matricula_id: int, situacao: str, motivo: str = '') -> bool:
        """Transferência ou desistência: encerra a matrícula e inativa o aluno."""
        if situacao not in ('transferido', 'desistente'):
            raise ErroNegocio('Situação inválida (use transferido ou desistente)')
        with self.transacao() as t:
            m = t.um('SELECT * FROM matriculas WHERE id = ?', (matricula_id,))
            if not m:
                return False
            if m['status'] != 'cursando':
                raise ErroNegocio('Só é possível alterar a situação de uma matrícula em andamento')
            calculo = self._calcular(t, m)
            self._finalizar_matricula(t, m, calculo, situacao)
            if motivo:
                t.executar('UPDATE matriculas SET observacao = ? WHERE id = ?', (motivo, matricula_id))
            t.executar('UPDATE alunos SET situacao = ? WHERE id = ?', (situacao, m['aluno_id']))
            return True

    # ===== REMATRÍCULA =====

    def _escolher_turma(self, t, ano_letivo_id: int, nivel_id: int, turno: Optional[str],
                        permitir_excedente: bool = False) -> Optional[Dict]:
        candidatas = []
        for turma in t.consultar('SELECT * FROM series WHERE ano_letivo_id = ? AND nivel_id = ? ORDER BY nome',
                                 (ano_letivo_id, nivel_id)):
            ocupacao = self._ocupacao(t, turma['id'])
            if turma['vagas'] and ocupacao >= turma['vagas'] and not permitir_excedente:
                continue
            candidatas.append((turma['turno'] != turno, ocupacao, turma['nome'], turma))
        return min(candidatas, key=lambda c: c[:3])[3] if candidatas else None

    def _situacao_rematricula(self, t, aluno: Dict, destino: Dict, permitir_excedente: bool = False) -> Dict:
        """Descreve o que aconteceria com o aluno na rematrícula para o ano de destino."""
        item = {'aluno_id': aluno['id'], 'aluno_nome': aluno['nome'], 'aluno_matricula': aluno['matricula'],
                'pode_confirmar': False, 'concluira': False, 'observacao': ''}
        ultima = t.um('SELECT m.*, al.ano FROM matriculas m JOIN anos_letivos al ON al.id = m.ano_letivo_id '
                      'WHERE m.aluno_id = ? ORDER BY al.ano DESC', (aluno['id'],))
        if not ultima:
            item['observacao'] = 'Aluno sem matrícula anterior'
            return item
        if ultima['ano'] >= destino['ano']:
            item['observacao'] = f"Já possui matrícula em {ultima['ano']}"
            item['ja_matriculado'] = True
            return item
        origem = t.um('SELECT nome, turno FROM series WHERE id = ?', (ultima['serie_id'],)) or {}
        item.update({'turma_origem': origem.get('nome'), 'ano_origem': ultima['ano'],
                     'matricula_origem_id': ultima['id'], 'resultado': ultima['status']})
        if ultima['status'] == 'cursando':
            item['observacao'] = f"Aguardando o encerramento do ano letivo {ultima['ano']}"
            return item
        if ultima['status'] not in RESULTADOS:
            item['observacao'] = f"Matrícula {ultima['status']}"
            return item
        nivel = t.um('SELECT * FROM niveis WHERE id = ?', (ultima['nivel_id'],)) if ultima['nivel_id'] else None
        if not nivel:
            item['observacao'] = 'A turma de origem não tem nível definido'
            return item
        proximo = nivel if ultima['status'] == 'reprovado' else self._proximo_nivel(t, nivel['id'])
        if not proximo:
            item.update({'pode_confirmar': True, 'concluira': True, 'nivel_destino': None,
                         'observacao': f"Conclui o {nivel['nome']} (último nível da escola)"})
            return item
        turma = self._escolher_turma(t, destino['id'], proximo['id'], origem.get('turno'), permitir_excedente)
        item.update({'nivel_destino': proximo['nome'], 'nivel_destino_id': proximo['id'],
                     'turma_sugerida_id': turma['id'] if turma else None,
                     'turma_sugerida': turma['nome'] if turma else None})
        if turma:
            item['pode_confirmar'] = True
        else:
            item['observacao'] = f"Sem turma com vaga em {proximo['nome']} no ano {destino['ano']}"
        return item

    def previa_rematricula(self, ano_destino_id: int) -> List[Dict]:
        with self.transacao() as t:
            destino = t.um('SELECT * FROM anos_letivos WHERE id = ?', (ano_destino_id,))
            if not destino:
                raise ErroNegocio('Ano letivo não encontrado')
            alunos = t.consultar("SELECT id, nome, matricula FROM alunos WHERE situacao = 'ativo' ORDER BY nome")
            itens = [self._situacao_rematricula(t, a, destino) for a in alunos]
            return [i for i in itens if not i.get('ja_matriculado')]

    def rematricular(self, aluno_id: int, ano_destino_id: int, serie_id: Optional[int] = None,
                     permitir_excedente: bool = False) -> Dict:
        """Confirma a rematrícula: promove o aluno aprovado (ou mantém o reprovado) e o move para a turma."""
        with self.transacao() as t:
            aluno = t.um("SELECT id, nome, matricula, situacao FROM alunos WHERE id = ?", (aluno_id,))
            destino = t.um('SELECT * FROM anos_letivos WHERE id = ?', (ano_destino_id,))
            if not aluno or not destino:
                raise ErroNegocio('Aluno ou ano letivo não encontrado')
            if aluno['situacao'] != 'ativo':
                raise ErroNegocio('Apenas alunos ativos podem ser rematriculados')
            if destino['status'] == 'encerrado':
                raise ErroNegocio('O ano letivo de destino está encerrado')
            situacao = self._situacao_rematricula(t, aluno, destino, permitir_excedente)
            if not situacao['pode_confirmar']:
                raise ErroNegocio(situacao['observacao'] or 'Rematrícula não permitida')
            origem = t.um('SELECT * FROM matriculas WHERE id = ?', (situacao['matricula_origem_id'],))

            if situacao['concluira']:
                t.executar("UPDATE matriculas SET status = 'concluido' WHERE id = ?", (origem['id'],))
                t.executar("UPDATE alunos SET situacao = 'egresso' WHERE id = ?", (aluno_id,))
                return {'aluno_id': aluno_id, 'concluido': True, 'mensagem': situacao['observacao']}

            if serie_id:
                turma = t.um('SELECT * FROM series WHERE id = ?', (serie_id,))
                if not turma or turma['ano_letivo_id'] != ano_destino_id:
                    raise ErroNegocio('A turma escolhida não pertence ao ano letivo de destino')
                if turma['nivel_id'] != situacao['nivel_destino_id']:
                    raise ErroNegocio(f"A turma escolhida não é do nível {situacao['nivel_destino']}")
            else:
                turma = self._escolher_turma(t, ano_destino_id, situacao['nivel_destino_id'],
                                             (t.um('SELECT turno FROM series WHERE id = ?', (origem['serie_id'],)) or {}).get('turno'),
                                             permitir_excedente)
            matricula_id = self._criar_matricula(t, aluno_id, turma, 'rematricula', permitir_excedente)
            t.executar('UPDATE alunos SET serie_id = ? WHERE id = ?', (turma['id'], aluno_id))
            return {'aluno_id': aluno_id, 'concluido': False, 'matricula_id': matricula_id,
                    'serie_id': turma['id'], 'serie_nome': turma['nome'], 'nivel': situacao['nivel_destino'],
                    'resultado_anterior': situacao['resultado']}

    def rematricular_lote(self, ano_destino_id: int, aluno_ids: Optional[List[int]] = None,
                          permitir_excedente: bool = False) -> List[Dict]:
        """Confirma a rematrícula de vários alunos; cada um é independente (falha de um não afeta os outros)."""
        if aluno_ids is None:
            aluno_ids = [i['aluno_id'] for i in self.previa_rematricula(ano_destino_id) if i['pode_confirmar']]
        resultados = []
        for aluno_id in aluno_ids:
            try:
                resultados.append(dict(self.rematricular(aluno_id, ano_destino_id, None, permitir_excedente), ok=True))
            except ErroNegocio as e:
                resultados.append({'aluno_id': aluno_id, 'ok': False, 'erro': str(e)})
        return resultados

    # ===== RESPONSÁVEIS =====

    def listar_responsaveis_aluno(self, aluno_id: int) -> List[Dict]:
        return self.consultar(
            '''SELECT r.*, ar.parentesco, ar.principal, ar.financeiro FROM aluno_responsaveis ar
               JOIN responsaveis r ON r.id = ar.responsavel_id WHERE ar.aluno_id = ?
               ORDER BY ar.principal DESC, r.nome''', (aluno_id,))

    def _atualizar_principal_pelo_legado(self, t, aluno_id: int):
        """Reflete na tabela de responsáveis a edição dos campos antigos do aluno."""
        aluno = t.um('SELECT responsavel, cpf_responsavel, telefone FROM alunos WHERE id = ?', (aluno_id,))
        if not aluno or not nulo(aluno['responsavel']):
            return
        principal = t.um('SELECT responsavel_id AS id FROM aluno_responsaveis WHERE aluno_id = ? '
                         'ORDER BY principal DESC, id LIMIT 1', (aluno_id,))
        cpf = nulo(aluno['cpf_responsavel'])
        if not principal:
            self._vincular_responsavel(t, aluno_id, {'nome': aluno['responsavel'], 'cpf': cpf,
                                                     'telefone': aluno['telefone']},
                                       'responsavel_legal', True, True, sincronizar=False)
            return
        t.executar('UPDATE responsaveis SET nome = ?, telefone = ? WHERE id = ?',
                   (aluno['responsavel'], nulo(aluno['telefone']), principal['id']))
        if cpf and not t.um('SELECT id FROM responsaveis WHERE cpf = ? AND id != ?', (cpf, principal['id'])):
            t.executar('UPDATE responsaveis SET cpf = ? WHERE id = ?', (cpf, principal['id']))

    def _sincronizar_legado(self, t, aluno_id: int):
        """Mantém alunos.responsavel/cpf_responsavel/telefone com o responsável principal."""
        principal = t.um('SELECT r.nome, r.cpf, r.telefone FROM aluno_responsaveis ar JOIN responsaveis r '
                         'ON r.id = ar.responsavel_id WHERE ar.aluno_id = ? ORDER BY ar.principal DESC, ar.id LIMIT 1',
                         (aluno_id,))
        if principal:
            t.executar('UPDATE alunos SET responsavel = ?, cpf_responsavel = ?, telefone = ? WHERE id = ?',
                       (principal['nome'], principal['cpf'] or '', principal['telefone'] or '', aluno_id))

    def _vincular_responsavel(self, t, aluno_id: int, dados: Dict, parentesco: Optional[str],
                              principal: bool, financeiro: bool, sincronizar: bool = True) -> int:
        cpf = nulo(dados.get('cpf'))
        responsavel = t.um('SELECT id FROM responsaveis WHERE cpf = ?', (cpf,)) if cpf else None
        campos = {c: nulo(dados.get(c)) for c in ('telefone', 'telefone2', 'email', 'endereco', 'profissao')}
        if responsavel:
            responsavel_id = responsavel['id']
            for coluna, valor in campos.items():
                if valor:
                    t.executar(f'UPDATE responsaveis SET {coluna} = ? WHERE id = ?', (valor, responsavel_id))
        else:
            responsavel_id = t.inserir(
                'INSERT INTO responsaveis (nome, cpf, telefone, telefone2, email, endereco, profissao) '
                'VALUES (?, ?, ?, ?, ?, ?, ?)',
                (dados['nome'], cpf, campos['telefone'], campos['telefone2'], campos['email'],
                 campos['endereco'], campos['profissao']))
        if t.um('SELECT id FROM aluno_responsaveis WHERE aluno_id = ? AND responsavel_id = ?',
                (aluno_id, responsavel_id)):
            raise ErroNegocio('Este responsável já está vinculado ao aluno')
        if principal:
            t.executar('UPDATE aluno_responsaveis SET principal = ? WHERE aluno_id = ?', (False, aluno_id))
        elif not t.um('SELECT id FROM aluno_responsaveis WHERE aluno_id = ?', (aluno_id,)):
            principal = True
        t.executar('INSERT INTO aluno_responsaveis (aluno_id, responsavel_id, parentesco, principal, financeiro) '
                   'VALUES (?, ?, ?, ?, ?)', (aluno_id, responsavel_id, parentesco, bool(principal), bool(financeiro)))
        if sincronizar:
            self._sincronizar_legado(t, aluno_id)
        return responsavel_id

    def adicionar_responsavel_aluno(self, aluno_id: int, dados: Dict, parentesco: Optional[str] = None,
                                    principal: bool = False, financeiro: bool = False) -> int:
        try:
            with self.transacao() as t:
                if not t.um('SELECT id FROM alunos WHERE id = ?', (aluno_id,)):
                    raise ErroNegocio('Aluno não encontrado')
                return self._vincular_responsavel(t, aluno_id, dados, parentesco, principal, financeiro)
        except ERROS_INTEGRIDADE:
            raise ErroNegocio('CPF já cadastrado para outro responsável')

    def atualizar_responsavel_aluno(self, aluno_id: int, responsavel_id: int, dados: Dict,
                                    parentesco=None, principal=None, financeiro=None) -> bool:
        try:
            with self.transacao() as t:
                if not t.um('SELECT id FROM aluno_responsaveis WHERE aluno_id = ? AND responsavel_id = ?',
                            (aluno_id, responsavel_id)):
                    return False
                for coluna in ('nome', 'cpf', 'telefone', 'telefone2', 'email', 'endereco', 'profissao'):
                    if coluna in dados and (coluna != 'nome' or nulo(dados[coluna])):
                        t.executar(f'UPDATE responsaveis SET {coluna} = ? WHERE id = ?',
                                   (nulo(dados[coluna]), responsavel_id))
                if principal:
                    t.executar('UPDATE aluno_responsaveis SET principal = ? WHERE aluno_id = ?', (False, aluno_id))
                for coluna, valor in (('parentesco', parentesco), ('principal', principal), ('financeiro', financeiro)):
                    if valor is not None:
                        t.executar(f'UPDATE aluno_responsaveis SET {coluna} = ? WHERE aluno_id = ? AND responsavel_id = ?',
                                   (valor if coluna == 'parentesco' else bool(valor), aluno_id, responsavel_id))
                self._sincronizar_legado(t, aluno_id)
                return True
        except ERROS_INTEGRIDADE:
            raise ErroNegocio('CPF já cadastrado para outro responsável')

    def remover_responsavel_aluno(self, aluno_id: int, responsavel_id: int) -> bool:
        with self.transacao() as t:
            removido = t.executar('DELETE FROM aluno_responsaveis WHERE aluno_id = ? AND responsavel_id = ?',
                                  (aluno_id, responsavel_id)) > 0
            if removido and not t.um('SELECT id FROM aluno_responsaveis WHERE responsavel_id = ?', (responsavel_id,)):
                t.executar('DELETE FROM responsaveis WHERE id = ?', (responsavel_id,))
            if removido:
                restante = t.um('SELECT id, responsavel_id FROM aluno_responsaveis WHERE aluno_id = ? ORDER BY id',
                                (aluno_id,))
                if restante and not t.um('SELECT id FROM aluno_responsaveis WHERE aluno_id = ? AND principal = ?',
                                         (aluno_id, True)):
                    t.executar('UPDATE aluno_responsaveis SET principal = ? WHERE id = ?', (True, restante['id']))
                self._sincronizar_legado(t, aluno_id)
            return removido

    # ===== HISTÓRICO ESCOLAR (INCLUSIVE RETROATIVO) =====

    def _historico_com_disciplinas(self, t, historico: Dict) -> Dict:
        historico['disciplinas'] = t.consultar(
            'SELECT disciplina, b1, b2, b3, b4, media_final, faltas, carga_horaria FROM historico_disciplinas '
            'WHERE historico_id = ? ORDER BY disciplina', (historico['id'],))
        return historico

    def listar_historicos(self, aluno_id: int) -> List[Dict]:
        with self.transacao() as t:
            return [self._historico_com_disciplinas(t, h) for h in
                    t.consultar('SELECT * FROM historico_escolar WHERE aluno_id = ? ORDER BY ano', (aluno_id,))]

    def obter_historico(self, historico_id: int) -> Optional[Dict]:
        with self.transacao() as t:
            h = t.um('SELECT * FROM historico_escolar WHERE id = ?', (historico_id,))
            return self._historico_com_disciplinas(t, h) if h else None

    def salvar_historico(self, aluno_id: int, dados: Dict, disciplinas: List[Dict],
                         historico_id: Optional[int] = None) -> int:
        """Cria/atualiza o histórico de um ano já cursado (registro retroativo) com as notas por disciplina."""
        campos = ('ano', 'nivel_id', 'serie_nome', 'escola', 'cidade_uf', 'resultado', 'media_geral',
                  'frequencia_percentual', 'dias_letivos', 'faltas', 'carga_horaria_total', 'observacao')
        valores = {c: dados.get(c) for c in campos}
        for item in disciplinas:
            if item.get('media_final') is None:
                item['media_final'] = _media([item.get(b) for b in ('b1', 'b2', 'b3', 'b4')])
        if valores['media_geral'] is None:
            valores['media_geral'] = _media([d['media_final'] for d in disciplinas])
        try:
            with self.transacao() as t:
                if not t.um('SELECT id FROM alunos WHERE id = ?', (aluno_id,)):
                    raise ErroNegocio('Aluno não encontrado')
                if historico_id:
                    if not t.um('SELECT id FROM historico_escolar WHERE id = ? AND aluno_id = ?',
                                (historico_id, aluno_id)):
                        raise ErroNegocio('Histórico não encontrado')
                    t.executar(f"UPDATE historico_escolar SET {', '.join(c + ' = ?' for c in campos)} WHERE id = ?",
                               tuple(valores.values()) + (historico_id,))
                    t.executar('DELETE FROM historico_disciplinas WHERE historico_id = ?', (historico_id,))
                else:
                    historico_id = t.inserir(
                        f"INSERT INTO historico_escolar (aluno_id, origem, {', '.join(campos)}) "
                        f"VALUES (?, 'retroativo', {', '.join('?' * len(campos))})",
                        (aluno_id,) + tuple(valores.values()))
                for d in disciplinas:
                    t.executar('INSERT INTO historico_disciplinas (historico_id, disciplina, b1, b2, b3, b4, '
                               'media_final, faltas, carga_horaria) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                               (historico_id, d['disciplina'], d.get('b1'), d.get('b2'), d.get('b3'), d.get('b4'),
                                d['media_final'], d.get('faltas'), d.get('carga_horaria')))
                return historico_id
        except ERROS_INTEGRIDADE:
            raise ErroNegocio(f"O aluno já possui histórico registrado para {dados.get('ano')}")

    def excluir_historico(self, historico_id: int) -> bool:
        with self.transacao() as t:
            t.executar('DELETE FROM historico_disciplinas WHERE historico_id = ?', (historico_id,))
            return t.executar('DELETE FROM historico_escolar WHERE id = ?', (historico_id,)) > 0

    def historico_completo(self, aluno_id: int) -> List[Dict]:
        """Todos os anos do aluno em ordem: retroativos, fechados pelo sistema e o ano em andamento."""
        with self.transacao() as t:
            registros = [self._historico_com_disciplinas(t, h) for h in
                         t.consultar('SELECT * FROM historico_escolar WHERE aluno_id = ? ORDER BY ano', (aluno_id,))]
            anos = {r['ano'] for r in registros}
            for m in t.consultar("SELECT m.*, al.ano FROM matriculas m JOIN anos_letivos al ON al.id = m.ano_letivo_id "
                                 "WHERE m.aluno_id = ? AND m.status = 'cursando' ORDER BY al.ano", (aluno_id,)):
                if m['ano'] in anos:
                    continue
                calculo = self._calcular(t, m)
                nivel = t.um('SELECT nome FROM niveis WHERE id = ?', (m['nivel_id'],)) if m['nivel_id'] else None
                serie = t.um('SELECT nome FROM series WHERE id = ?', (m['serie_id'],))
                registros.append({
                    'id': None, 'aluno_id': aluno_id, 'ano': m['ano'], 'nivel_id': m['nivel_id'],
                    'serie_nome': (nivel or serie or {}).get('nome', ''), 'escola': config.ESCOLA_NOME,
                    'cidade_uf': config.ESCOLA_CIDADE_UF, 'origem': 'andamento', 'matricula_id': m['id'],
                    'resultado': 'em_andamento', 'media_geral': calculo['media_geral'],
                    'frequencia_percentual': calculo['frequencia_percentual'],
                    'dias_letivos': calculo['dias_letivos'], 'faltas': calculo['faltas'],
                    'carga_horaria_total': None, 'observacao': '',
                    'disciplinas': [{**{k: d[k] for k in ('disciplina', 'b1', 'b2', 'b3', 'b4')},
                                     'media_final': d['media_final'], 'faltas': None, 'carga_horaria': None}
                                    for d in calculo['disciplinas']]})
            return sorted(registros, key=lambda r: r['ano'])

    # ===== FICHA INDIVIDUAL DO ALUNO =====
    # Montada na hora a partir das notas e da frequência lançadas pelo professor: não precisa de
    # preenchimento manual e está sempre atualizada.

    @staticmethod
    def _bimestres_por_divisao(inicio: str, fim: str) -> List[Dict]:
        """Sem períodos cadastrados nos prazos, divide o ano letivo em 4 partes iguais."""
        d0, d1 = date.fromisoformat(inicio[:10]), date.fromisoformat(fim[:10])
        passo = max((d1 - d0).days + 1, 4) / 4
        periodos = []
        for b in range(4):
            ini = d0 + timedelta(days=round(passo * b))
            fim_b = d1 if b == 3 else d0 + timedelta(days=round(passo * (b + 1)) - 1)
            periodos.append({'bimestre': b + 1, 'periodo_inicio': ini.isoformat(), 'periodo_fim': fim_b.isoformat()})
        return periodos

    def ficha_individual(self, aluno_id: int, ano: Optional[int] = None) -> Dict[str, Any]:
        """Ficha individual: notas por disciplina e bimestre, faltas por bimestre, resultado e histórico."""
        anos_historico = self.historico_completo(aluno_id)
        with self.transacao() as t:
            matriculas = t.consultar(
                '''SELECT m.*, al.ano, s.nome AS serie_nome, s.turno, n.nome AS nivel_nome FROM matriculas m
                   JOIN anos_letivos al ON al.id = m.ano_letivo_id
                   LEFT JOIN series s ON s.id = m.serie_id LEFT JOIN niveis n ON n.id = m.nivel_id
                   WHERE m.aluno_id = ? ORDER BY al.ano''', (aluno_id,))
            if not matriculas:
                raise ErroNegocio('O aluno não possui matrícula em nenhum ano letivo')
            if ano is None:
                matricula = next((m for m in reversed(matriculas) if m['status'] == 'cursando'), matriculas[-1])
            else:
                matricula = next((m for m in matriculas if m['ano'] == ano), None)
                if not matricula:
                    raise ErroNegocio(f'O aluno não possui matrícula em {ano}')

            ano_letivo = t.um('SELECT * FROM anos_letivos WHERE id = ?', (matricula['ano_letivo_id'],))
            calculo = self._calcular(t, matricula)

            # Notas detalhadas (AVM, AVB, REC, MB) e observações do professor
            detalhes: Dict[str, Dict[int, Dict]] = {}
            observacoes = []
            for n in t.consultar(
                    '''SELECT n.disciplina, n.bimestre, n.nota, n.avm, n.avb, n.rec, n.mb, n.observacao,
                              p.nome AS professor_nome FROM notas n LEFT JOIN professores p ON p.id = n.professor_id
                       WHERE n.aluno_id = ? AND n.ano_letivo_id = ? ORDER BY n.bimestre''',
                    (aluno_id, ano_letivo['id'])):
                detalhes.setdefault(n['disciplina'].casefold(), {})[n['bimestre']] = n
                if n['observacao']:
                    observacoes.append({'disciplina': n['disciplina'], 'bimestre': n['bimestre'],
                                        'professor': n['professor_nome'], 'texto': n['observacao']})

            disciplinas = []
            for d in calculo['disciplinas']:
                por_bim = detalhes.get(d['disciplina'].casefold(), {})
                bimestres = []
                for b in (1, 2, 3, 4):
                    n = por_bim.get(b) or {}
                    bimestres.append({'bimestre': b, 'avm': n.get('avm'), 'avb': n.get('avb'), 'rec': n.get('rec'),
                                      'nota': d[f'b{b}']})
                professores = sorted({n['professor_nome'] for n in por_bim.values() if n.get('professor_nome')})
                if d['media_final'] is not None:
                    situacao = 'aprovado' if d['media_final'] >= config.MEDIA_APROVACAO else 'reprovado'
                else:
                    situacao = 'em_andamento'
                disciplinas.append({'disciplina': d['disciplina'], 'professores': professores, 'bimestres': bimestres,
                                    'media_parcial': d['media_parcial'], 'media_final': d['media_final'],
                                    'situacao': situacao})

            # Frequência por bimestre (dias letivos registrados × faltas)
            inicio, fim = self.intervalo_ano_letivo(ano_letivo)
            prazos = [p for p in self._prazos_do_ano(t, ano_letivo['id']) if p['periodo_inicio'] and p['periodo_fim']]
            periodos = prazos or self._bimestres_por_divisao(inicio, fim)
            freq = {b: {'bimestre': b, 'dias_letivos': 0, 'faltas': 0, 'presencas': 0} for b in (1, 2, 3, 4)}
            for f in t.consultar('SELECT data, presente, observacao FROM frequencia '
                                 'WHERE aluno_id = ? AND data BETWEEN ? AND ?', (aluno_id, inicio, fim)):
                obs = f['observacao'] or ''
                if 'SEM_AULA' in obs or 'FERIADO' in obs or not eh_dia_util(f['data']):
                    continue
                b = self._bimestre_da_data(periodos, str(f['data'])) or 1
                freq[b]['dias_letivos'] += 1
                freq[b]['presencas' if f['presente'] else 'faltas'] += 1
            frequencia = []
            for b in (1, 2, 3, 4):
                item = freq[b]
                item['percentual'] = (round(item['presencas'] / item['dias_letivos'] * 100, 1)
                                      if item['dias_letivos'] else None)
                frequencia.append(item)

            historico = [{'ano': h['ano'], 'serie_nome': h['serie_nome'], 'escola': h.get('escola'),
                          'resultado': h['resultado'],
                          'media_geral': h['media_geral'] if h['media_geral'] is not None
                          else _media([_media([d.get(b) for b in ('b1', 'b2', 'b3', 'b4')])
                                       for d in h.get('disciplinas') or []]),
                          'frequencia_percentual': h['frequencia_percentual']}
                         for h in anos_historico]

            return {
                'ano': ano_letivo['ano'], 'anos_disponiveis': [m['ano'] for m in matriculas],
                'ano_status': ano_letivo['status'],
                'matricula': {'id': matricula['id'], 'serie_nome': matricula['serie_nome'],
                              'nivel_nome': matricula['nivel_nome'], 'turno': matricula['turno'],
                              'status': matricula['status'], 'data_matricula': matricula['data_matricula']},
                'disciplinas': disciplinas, 'frequencia': frequencia,
                'frequencia_total': {'dias_letivos': calculo['dias_letivos'], 'faltas': calculo['faltas'],
                                     'percentual': calculo['frequencia_percentual']},
                'media_geral': calculo['media_geral'],
                'media_geral_parcial': _media([d['media_parcial'] for d in disciplinas]),
                'resultado': calculo['resultado'] if ano_letivo['status'] == 'encerrado' or calculo['manual']
                else ('em_andamento' if calculo['resultado'] == 'pendente' else calculo['resultado']),
                'resultado_calculado': calculo['resultado_calculado'], 'pendencias': calculo['pendencias'],
                'motivos': calculo['motivos'], 'observacoes': observacoes, 'historico': historico,
                'media_aprovacao': config.MEDIA_APROVACAO,
                'frequencia_minima': config.FREQUENCIA_MINIMA_APROVACAO,
                'gerado_em': datetime.now().strftime('%Y-%m-%d %H:%M')}

    # ===== PRAZOS DE LANÇAMENTO E REABERTURA =====
    # O professor só lança (notas, faltas, atividades) dentro da janela do bimestre ou com reabertura
    # vigente; coordenação e administração não dependem do prazo (a checagem é feita só para professores).

    @staticmethod
    def _formatar_data(valor: Optional[str]) -> str:
        return '/'.join(reversed(valor[:10].split('-'))) if valor else ''

    def _prazos_do_ano(self, t, ano_letivo_id: int) -> List[Dict]:
        return t.consultar('SELECT * FROM prazos_lancamento WHERE ano_letivo_id = ? ORDER BY bimestre',
                           (ano_letivo_id,))

    @staticmethod
    def _bimestre_da_data(prazos: List[Dict], data: str) -> Optional[int]:
        """Bimestre a que uma data pertence (datas fora dos períodos vão para o bimestre mais próximo já iniciado)."""
        com_periodo = [p for p in prazos if p['periodo_inicio'] and p['periodo_fim']]
        if not com_periodo:
            return None
        data = data[:10]
        for p in com_periodo:
            if p['periodo_inicio'] <= data <= p['periodo_fim']:
                return p['bimestre']
        for p in com_periodo:
            if p['periodo_fim'] >= data:
                return p['bimestre']
        return com_periodo[-1]['bimestre']

    def _reabertura_vigente(self, t, ano_letivo_id: int, bimestre: int, professor_id: Optional[int],
                            serie_id: Optional[int], hoje: str) -> Optional[Dict]:
        return t.um(
            '''SELECT * FROM reaberturas_prazo WHERE ano_letivo_id = ? AND bimestre = ? AND revogada = ?
               AND ate >= ? AND (professor_id IS NULL OR professor_id = ?)
               AND (serie_id IS NULL OR serie_id = ?) ORDER BY ate DESC''',
            (ano_letivo_id, bimestre, False, hoje, professor_id, serie_id))

    def verificar_prazo(self, professor_id: int, serie_id: int, bimestre: Optional[int] = None,
                        data: Optional[str] = None, hoje: Optional[date] = None) -> Optional[str]:
        """Mensagem de bloqueio se o professor não puder lançar agora; None se estiver liberado.
        Sem prazos cadastrados para o ano letivo, o lançamento é livre."""
        hoje_s = (hoje or date.today()).isoformat()
        with self.transacao() as t:
            turma = t.um('SELECT ano_letivo_id FROM series WHERE id = ?', (serie_id,))
            if not turma or not turma['ano_letivo_id']:
                return None
            prazos = self._prazos_do_ano(t, turma['ano_letivo_id'])
            if not prazos:
                return None
            if bimestre is None:
                bimestre = self._bimestre_da_data(prazos, data) if data else None
            prazo = next((p for p in prazos if p['bimestre'] == bimestre), None)
            if not prazo:
                return None
            inicio, fim = prazo['lancamento_inicio'], prazo['lancamento_fim']
            if (not inicio or hoje_s >= inicio) and (not fim or hoje_s <= fim):
                return None
            if self._reabertura_vigente(t, turma['ano_letivo_id'], bimestre, professor_id, serie_id, hoje_s):
                return None
            if inicio and hoje_s < inicio:
                return f'O lançamento do {bimestre}º bimestre abre em {self._formatar_data(inicio)}.'
            return (f'O prazo de lançamento do {bimestre}º bimestre encerrou em {self._formatar_data(fim)}. '
                    'Solicite a reabertura à coordenação pedagógica.')

    def situacao_prazos(self, serie_id: int, professor_id: Optional[int] = None,
                        hoje: Optional[date] = None) -> List[Dict]:
        """Situação de cada bimestre para a turma (aberto, reaberto, fechado ou futuro)."""
        hoje_s = (hoje or date.today()).isoformat()
        with self.transacao() as t:
            turma = t.um('SELECT ano_letivo_id FROM series WHERE id = ?', (serie_id,))
            if not turma or not turma['ano_letivo_id']:
                return []
            resultado = []
            for p in self._prazos_do_ano(t, turma['ano_letivo_id']):
                inicio, fim = p['lancamento_inicio'], p['lancamento_fim']
                if (not inicio or hoje_s >= inicio) and (not fim or hoje_s <= fim):
                    situacao, ate = 'aberto', fim
                else:
                    reab = self._reabertura_vigente(t, turma['ano_letivo_id'], p['bimestre'], professor_id,
                                                    serie_id, hoje_s)
                    if reab:
                        situacao, ate = 'reaberto', reab['ate']
                    elif inicio and hoje_s < inicio:
                        situacao, ate = 'futuro', inicio
                    else:
                        situacao, ate = 'fechado', fim
                resultado.append({**p, 'situacao': situacao, 'ate': ate})
            return resultado

    def listar_prazos(self, ano_letivo_id: int) -> Dict[str, List[Dict]]:
        with self.transacao() as t:
            return {'prazos': self._prazos_do_ano(t, ano_letivo_id),
                    'reaberturas': t.consultar(
                        '''SELECT r.*, p.nome AS professor_nome, s.nome AS serie_nome FROM reaberturas_prazo r
                           LEFT JOIN professores p ON p.id = r.professor_id LEFT JOIN series s ON s.id = r.serie_id
                           WHERE r.ano_letivo_id = ? ORDER BY r.id DESC''', (ano_letivo_id,))}

    def salvar_prazos(self, ano_letivo_id: int, itens: List[Dict]) -> int:
        with self.transacao() as t:
            if not t.um('SELECT id FROM anos_letivos WHERE id = ?', (ano_letivo_id,)):
                raise ErroNegocio('Ano letivo não encontrado')
            for item in itens:
                bimestre = item['bimestre']
                if bimestre not in config.BIMESTRES:
                    raise ErroNegocio('Bimestre inválido')
                for inicio, fim, rotulo in (('periodo_inicio', 'periodo_fim', 'período do bimestre'),
                                            ('lancamento_inicio', 'lancamento_fim', 'prazo de lançamento')):
                    if item.get(inicio) and item.get(fim) and item[inicio] > item[fim]:
                        raise ErroNegocio(f'No {bimestre}º bimestre, o início do {rotulo} é posterior ao fim')
                valores = (item.get('periodo_inicio'), item.get('periodo_fim'),
                           item.get('lancamento_inicio'), item.get('lancamento_fim'))
                if t.um('SELECT id FROM prazos_lancamento WHERE ano_letivo_id = ? AND bimestre = ?',
                        (ano_letivo_id, bimestre)):
                    t.executar('''UPDATE prazos_lancamento SET periodo_inicio = ?, periodo_fim = ?,
                                  lancamento_inicio = ?, lancamento_fim = ? WHERE ano_letivo_id = ? AND bimestre = ?''',
                               valores + (ano_letivo_id, bimestre))
                else:
                    t.executar('''INSERT INTO prazos_lancamento (periodo_inicio, periodo_fim, lancamento_inicio,
                                  lancamento_fim, ano_letivo_id, bimestre) VALUES (?, ?, ?, ?, ?, ?)''',
                               valores + (ano_letivo_id, bimestre))
            return len(itens)

    def gerar_prazos_padrao(self, ano_letivo_id: int, dias_extra: int = 7, substituir: bool = False) -> List[Dict]:
        """Divide o ano letivo (datas de início e fim) em 4 bimestres iguais; o prazo de lançamento
        vai do início do bimestre até 'dias_extra' dias depois do seu fim."""
        with self.transacao() as t:
            ano = t.um('SELECT * FROM anos_letivos WHERE id = ?', (ano_letivo_id,))
            if not ano:
                raise ErroNegocio('Ano letivo não encontrado')
            if not ano['data_inicio'] or not ano['data_fim']:
                raise ErroNegocio('Defina o início e o fim das aulas do ano letivo antes de gerar os prazos')
            if self._prazos_do_ano(t, ano_letivo_id) and not substituir:
                raise ErroNegocio('Já existem prazos cadastrados para este ano letivo')
            inicio = datetime.strptime(ano['data_inicio'], '%Y-%m-%d').date()
            fim = datetime.strptime(ano['data_fim'], '%Y-%m-%d').date()
            total = (fim - inicio).days + 1
            if total < len(config.BIMESTRES):
                raise ErroNegocio('Período do ano letivo curto demais')
            bloco = total // len(config.BIMESTRES)
            itens = []
            for i, bimestre in enumerate(config.BIMESTRES):
                p_ini = inicio + timedelta(days=i * bloco)
                p_fim = fim if i == len(config.BIMESTRES) - 1 else p_ini + timedelta(days=bloco - 1)
                itens.append({'bimestre': bimestre, 'periodo_inicio': p_ini.isoformat(),
                              'periodo_fim': p_fim.isoformat(), 'lancamento_inicio': p_ini.isoformat(),
                              'lancamento_fim': (p_fim + timedelta(days=dias_extra)).isoformat()})
        self.salvar_prazos(ano_letivo_id, itens)
        return itens

    def criar_reabertura(self, ano_letivo_id: int, bimestre: int, ate: str, motivo: str,
                         professor_id: Optional[int] = None, serie_id: Optional[int] = None,
                         criado_por: str = '', hoje: Optional[date] = None) -> int:
        with self.transacao() as t:
            if not t.um('SELECT id FROM prazos_lancamento WHERE ano_letivo_id = ? AND bimestre = ?',
                        (ano_letivo_id, bimestre)):
                raise ErroNegocio('Não há prazo cadastrado para este bimestre')
            if ate < (hoje or date.today()).isoformat():
                raise ErroNegocio('A data limite da reabertura não pode estar no passado')
            if professor_id and not t.um('SELECT id FROM professores WHERE id = ?', (professor_id,)):
                raise ErroNegocio('Professor não encontrado')
            if serie_id and not t.um('SELECT id FROM series WHERE id = ? AND ano_letivo_id = ?',
                                     (serie_id, ano_letivo_id)):
                raise ErroNegocio('A turma não pertence a este ano letivo')
            return t.inserir(
                '''INSERT INTO reaberturas_prazo (ano_letivo_id, bimestre, professor_id, serie_id, ate, motivo,
                                                  criado_por, revogada) VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                (ano_letivo_id, bimestre, professor_id, serie_id, ate, motivo, criado_por, False))

    def revogar_reabertura(self, reabertura_id: int) -> bool:
        return self.executar('UPDATE reaberturas_prazo SET revogada = ? WHERE id = ?', (True, reabertura_id)) > 0

    # ===== PROFESSOR RESPONSÁVEL (lançamentos feitos pela coordenação) =====

    def professores_da_turma(self, serie_id: int) -> List[Dict]:
        return self.consultar('''SELECT p.id, p.nome FROM professores p JOIN professor_serie ps
                                 ON ps.professor_id = p.id WHERE ps.serie_id = ? ORDER BY p.nome''', (serie_id,))

    def inferir_professor_nota(self, aluno_id: int, serie_id: int, disciplina: str, bimestre: int,
                               ano_letivo_id: Optional[int]) -> Optional[int]:
        """Professor a registrar numa nota lançada/corrigida pela coordenação: o que já lançou essa nota,
        senão o que leciona a disciplina na turma."""
        with self.transacao() as t:
            existente = t.um('SELECT professor_id FROM notas WHERE aluno_id = ? AND disciplina = ? AND bimestre = ? '
                             'AND (ano_letivo_id = ? OR ano_letivo_id IS NULL) ORDER BY id DESC',
                             (aluno_id, disciplina, bimestre, ano_letivo_id))
            if existente:
                return existente['professor_id']
            titular = t.um('''SELECT pds.professor_id FROM professor_disciplina_serie pds
                              JOIN disciplinas d ON d.id = pds.disciplina_id
                              WHERE pds.serie_id = ? AND d.nome = ? ORDER BY pds.id''', (serie_id, disciplina))
            return titular['professor_id'] if titular else None
