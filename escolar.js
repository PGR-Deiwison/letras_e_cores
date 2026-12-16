// Telas da estrutura acadêmica do painel administrativo:
// ano letivo, níveis e grade, rematrícula e ficha do aluno (responsáveis e histórico retroativo).
// Depende de API_URL, fetchComToken e escaparHtml definidos em painel-admin.html.

const ROTULO_STATUS_ANO = { planejado: 'Planejado', ativo: 'Ativo', encerrado: 'Encerrado' };
const ROTULO_TURNO = { manha: 'Manhã', tarde: 'Tarde', integral: 'Integral' };
const ROTULO_RESULTADO = {
    aprovado: 'Aprovado', reprovado: 'Reprovado', pendente: 'Pendente', cursando: 'Cursando',
    transferido: 'Transferido', concluido: 'Concluído', desistente: 'Desistente',
    em_andamento: 'Em andamento', arquivado: 'Arquivado'
};
const ROTULO_PARENTESCO = {
    mae: 'Mãe', pai: 'Pai', avo: 'Avó/Avô', tio: 'Tio/Tia', responsavel_legal: 'Responsável legal', outro: 'Outro'
};
const ESCOLAR = { anos: [], niveis: [], disciplinas: [], alunoFicha: null, historicoEditando: null };

const CELULA = 'padding: 8px; border: 1px solid #ddd; text-align: left;';

async function api(caminho, opcoes) {
    const resposta = await fetchComToken(`${API_URL}${caminho}`, opcoes);
    let corpo = null;
    try { corpo = await resposta.json(); } catch (e) { /* resposta sem corpo */ }
    return { ok: resposta.ok, status: resposta.status, corpo };
}

function avisar(resposta, padrao) {
    if (resposta.ok) {
        alert('✅ ' + ((resposta.corpo && resposta.corpo.mensagem) || padrao));
    } else {
        alert('❌ ' + ((resposta.corpo && resposta.corpo.erro) || 'Não foi possível concluir a operação'));
    }
    return resposta.ok;
}

function tabela(cabecalhos, linhas) {
    if (!linhas.length) return '<p style="color: #999;">Nenhum registro</p>';
    const th = cabecalhos.map(c => `<th style="${CELULA} background: #f0f0f0;">${c}</th>`).join('');
    const tr = linhas.map(l => `<tr>${l.map(c => `<td style="${CELULA}">${c}</td>`).join('')}</tr>`).join('');
    return `<table style="width: 100%; border-collapse: collapse;"><thead><tr>${th}</tr></thead><tbody>${tr}</tbody></table>`;
}

function botao(rotulo, acao, id, extra = '', classe = 'btn-secondary') {
    return `<button class="btn ${classe}" style="padding: 4px 10px; font-size: 0.85em; margin: 2px;" data-acao="${acao}" data-id="${id}" ${extra}>${rotulo}</button>`;
}

function preencherSelectNiveis(select, selecionado, vazio) {
    if (!select) return;
    let html = vazio ? `<option value="">${escaparHtml(vazio)}</option>` : '';
    ESCOLAR.niveis.filter(n => n.ativo || n.id === selecionado).forEach(n => {
        html += `<option value="${n.id}" ${n.id === selecionado ? 'selected' : ''}>${escaparHtml(n.nome)}</option>`;
    });
    select.innerHTML = html;
}

// Carrega anos letivos, níveis e disciplinas e atualiza os selects do formulário de turmas
async function carregarAuxiliaresTurma() {
    const [anos, niveis, disciplinas] = await Promise.all([api('/anos-letivos'), api('/niveis'), api('/disciplinas')]);
    ESCOLAR.anos = anos.ok ? anos.corpo : [];
    ESCOLAR.niveis = niveis.ok ? niveis.corpo : [];
    ESCOLAR.disciplinas = disciplinas.ok ? disciplinas.corpo : [];

    const selectAno = document.getElementById('serie-ano-letivo');
    if (selectAno) {
        const abertos = ESCOLAR.anos.filter(a => a.status !== 'encerrado').sort((a, b) => a.ano - b.ano);
        selectAno.innerHTML = abertos.length
            ? abertos.map(a => `<option value="${a.id}" ${a.status === 'ativo' ? 'selected' : ''}>${a.ano} (${ROTULO_STATUS_ANO[a.status]})</option>`).join('')
            : '<option value="">Cadastre um ano letivo primeiro</option>';
    }
    preencherSelectNiveis(document.getElementById('serie-nivel'), null, 'Selecione o nível');
}

// ===== INJEÇÃO DAS NOVAS ABAS =====

const HTML_ABAS = {
    'ano-letivo': `
        <div class="form-section">
            <h3>Novo Ano Letivo</h3>
            <form id="esc-form-ano">
                <div class="form-row">
                    <div class="form-group"><label>Ano *</label><input type="number" id="esc-ano" min="2000" max="2100" required></div>
                    <div class="form-group"><label>Início das aulas</label><input type="date" id="esc-ano-inicio"></div>
                    <div class="form-group"><label>Fim das aulas</label><input type="date" id="esc-ano-fim"></div>
                </div>
                <button type="submit" class="btn btn-primary">Criar Ano Letivo</button>
            </form>
        </div>
        <h3>Anos Letivos</h3>
        <p style="color:#666; margin-bottom: 10px;">Fluxo: crie o próximo ano → copie as turmas → encerre o ano atual (calcula aprovação) → confirme as rematrículas → ative o novo ano.</p>
        <div id="esc-lista-anos"></div>
        <div id="esc-resultados" style="margin-top: 20px;"></div>
        <div class="form-section" id="esc-prazos-secao" style="display:none;">
            <h3>Prazos de Lançamento (professores)</h3>
            <p style="color:#666; margin-bottom: 10px;">O professor só lança notas, faltas e atividades de um bimestre dentro do prazo. Depois dele, somente a coordenação altera — ou reabre o prazo para o professor completar o que falta.</p>
            <div class="form-row">
                <div class="form-group"><label>Ano letivo</label><select id="esc-prazos-ano"></select></div>
                <div class="form-group"><label>Dias extras após o fim do bimestre</label><input type="number" id="esc-prazos-extra" value="7" min="0" max="90"></div>
            </div>
            <button class="btn btn-secondary" id="esc-prazos-gerar">Gerar a partir das datas do ano</button>
            <div id="esc-prazos-tabela" style="margin-top: 12px;"></div>
            <button class="btn btn-primary" id="esc-prazos-salvar" style="margin-top: 10px;">Salvar Prazos</button>
            <h4 style="margin: 20px 0 8px;">Reabrir prazo</h4>
            <form id="esc-form-reabertura">
                <div class="form-row">
                    <div class="form-group"><label>Bimestre *</label>
                        <select id="esc-reab-bimestre"><option value="1">1º</option><option value="2">2º</option><option value="3">3º</option><option value="4">4º</option></select></div>
                    <div class="form-group"><label>Professor</label><select id="esc-reab-professor"></select></div>
                    <div class="form-group"><label>Turma</label><select id="esc-reab-turma"></select></div>
                    <div class="form-group"><label>Reaberto até *</label><input type="date" id="esc-reab-ate" required></div>
                </div>
                <div class="form-group"><label>Motivo *</label><input type="text" id="esc-reab-motivo" required maxlength="300" placeholder="Ex: faltam as notas de Matemática do 2º bimestre"></div>
                <button type="submit" class="btn btn-primary">Reabrir Prazo</button>
            </form>
            <div id="esc-reaberturas" style="margin-top: 15px;"></div>
        </div>
        <div class="form-section" style="margin-top: 30px;">
            <h3>Níveis de Ensino</h3>
            <p style="color:#666; margin-bottom: 10px;">A ordem define a progressão (aprovado no nível N vai para o N+1). Marque "promoção automática" para a Educação Infantil.</p>
            <form id="esc-form-nivel">
                <div class="form-row">
                    <div class="form-group"><label>Nome *</label><input type="text" id="esc-nivel-nome" required maxlength="100" placeholder="Ex: 6º Ano"></div>
                    <div class="form-group"><label>Ordem *</label><input type="number" id="esc-nivel-ordem" required min="1"></div>
                    <div class="form-group"><label><input type="checkbox" id="esc-nivel-auto"> Promoção automática</label></div>
                </div>
                <button type="submit" class="btn btn-primary">Adicionar Nível</button>
            </form>
            <div id="esc-lista-niveis" style="margin-top: 15px;"></div>
        </div>
        <div class="form-section">
            <h3>Grade Curricular</h3>
            <p style="color:#666; margin-bottom: 10px;">Disciplinas de cada nível. O resultado do ano só é calculado quando todas as disciplinas da grade têm as 4 notas bimestrais.</p>
            <div class="form-group"><label>Nível</label><select id="esc-grade-nivel"></select></div>
            <div id="esc-grade-disciplinas"></div>
            <button class="btn btn-primary" id="esc-grade-salvar" style="margin-top: 10px;">Salvar Grade</button>
        </div>`,
    'rematricula': `
        <div class="form-section">
            <h3>Rematrícula e Promoção Automática</h3>
            <p style="color:#666; margin-bottom: 10px;">Alunos aprovados vão para a turma do próximo nível; reprovados repetem o nível. Ao confirmar, o aluno já passa para a nova turma.</p>
            <div class="form-row">
                <div class="form-group"><label>Ano letivo de destino</label><select id="esc-remat-ano"></select></div>
                <div class="form-group"><label><input type="checkbox" id="esc-remat-excedente"> Permitir exceder as vagas</label></div>
            </div>
            <button class="btn btn-primary" id="esc-remat-previa">Gerar Prévia</button>
            <button class="btn btn-secondary" id="esc-remat-todos">Confirmar Todos os Aptos</button>
        </div>
        <div id="esc-remat-lista"></div>`,
    'ficha': `
        <div class="form-section">
            <h3>Ficha do Aluno</h3>
            <div class="form-row">
                <div class="form-group"><label>Aluno</label><select id="esc-ficha-aluno"></select></div>
            </div>
        </div>
        <div id="esc-ficha-corpo" style="display:none;">
            <div class="botoes-documentos" style="margin-bottom: 15px;">
                <button type="button" class="btn btn-primary" onclick="Documentos.abrir('ficha', ESCOLAR.alunoFicha)">📄 Ficha Individual</button>
                <button type="button" class="btn btn-secondary" onclick="Documentos.abrir('historico', ESCOLAR.alunoFicha)">📚 Histórico Escolar</button>
            </div>
            <div class="form-section"><h3>Matrículas por ano</h3><div id="esc-ficha-matriculas"></div></div>
            <div class="form-section">
                <h3>Responsáveis</h3>
                <div id="esc-ficha-responsaveis"></div>
                <form id="esc-form-resp" style="margin-top: 15px;">
                    <div class="form-row">
                        <div class="form-group"><label>Nome *</label><input type="text" id="esc-resp-nome" required maxlength="150"></div>
                        <div class="form-group"><label>CPF</label><input type="text" id="esc-resp-cpf" maxlength="14"></div>
                        <div class="form-group"><label>Parentesco</label>
                            <select id="esc-resp-parentesco">${Object.entries(ROTULO_PARENTESCO).map(([v, r]) => `<option value="${v}">${r}</option>`).join('')}</select></div>
                    </div>
                    <div class="form-row">
                        <div class="form-group"><label>Telefone</label><input type="text" id="esc-resp-telefone" maxlength="30"></div>
                        <div class="form-group"><label>Email</label><input type="email" id="esc-resp-email" maxlength="150"></div>
                        <div class="form-group"><label><input type="checkbox" id="esc-resp-principal"> Principal</label>
                            <label><input type="checkbox" id="esc-resp-financeiro"> Financeiro</label></div>
                    </div>
                    <button type="submit" class="btn btn-primary">Adicionar Responsável</button>
                </form>
            </div>
            <div class="form-section">
                <h3>Histórico Escolar</h3>
                <div id="esc-ficha-historico"></div>
            </div>
            <div class="form-section">
                <h3 id="esc-hist-titulo">Registrar Ano Anterior (retroativo)</h3>
                <p style="color:#666; margin-bottom: 10px;">Use para anos cursados antes do sistema, na própria escola ou em outra.</p>
                <form id="esc-form-hist">
                    <div class="form-row">
                        <div class="form-group"><label>Ano *</label><input type="number" id="esc-hist-ano" min="1990" max="2100" required></div>
                        <div class="form-group"><label>Série cursada *</label><input type="text" id="esc-hist-serie" required maxlength="100" placeholder="Ex: 2º Ano"></div>
                        <div class="form-group"><label>Resultado *</label>
                            <select id="esc-hist-resultado"><option value="aprovado">Aprovado</option><option value="reprovado">Reprovado</option><option value="transferido">Transferido</option></select></div>
                    </div>
                    <div class="form-row">
                        <div class="form-group"><label>Escola</label><input type="text" id="esc-hist-escola" maxlength="150" placeholder="Em branco = esta escola"></div>
                        <div class="form-group"><label>Cidade/UF</label><input type="text" id="esc-hist-cidade" maxlength="80"></div>
                        <div class="form-group"><label>Frequência (%)</label><input type="number" id="esc-hist-freq" min="0" max="100" step="0.1"></div>
                    </div>
                    <div class="form-group"><label>Observação</label><input type="text" id="esc-hist-obs" maxlength="500"></div>
                    <h4 style="margin: 10px 0;">Notas por disciplina</h4>
                    <div id="esc-hist-disciplinas"></div>
                    <datalist id="esc-lista-disciplinas"></datalist>
                    <button type="button" class="btn btn-secondary" id="esc-hist-add">+ Disciplina</button>
                    <button type="submit" class="btn btn-primary" id="esc-hist-salvar">Salvar Histórico</button>
                    <button type="button" class="btn btn-secondary" id="esc-hist-cancelar" style="display:none;">Cancelar edição</button>
                </form>
            </div>
        </div>`
};

function injetarAbas() {
    const abas = document.querySelector('.main-content > .nav-tabs');
    const painelUsuarios = document.getElementById('usuarios');
    if (!abas || !painelUsuarios) return;
    const botoes = [['ano-letivo', '📅 Ano Letivo'], ['rematricula', '🔁 Rematrícula'], ['ficha', '📁 Ficha do Aluno']];
    const referencia = abas.querySelector('[data-aba="usuarios"]');
    botoes.forEach(([aba, rotulo]) => {
        const b = document.createElement('button');
        b.dataset.aba = aba;
        b.textContent = rotulo;
        b.onclick = () => mostrarAba(aba);
        abas.insertBefore(b, referencia);
        const painel = document.createElement('div');
        painel.id = aba;
        painel.className = 'tab-pane';
        painel.innerHTML = HTML_ABAS[aba];
        painelUsuarios.parentNode.insertBefore(painel, painelUsuarios);
    });
    if (typeof aplicarAbasPermitidas === 'function') aplicarAbasPermitidas();
}

// ===== PRAZOS DE LANÇAMENTO E REABERTURA =====

const PODE_GERIR_PRAZOS = () => ['administrador', 'coordenador'].includes(PAPEL_ATUAL);
const dataBr = d => d ? d.split('-').reverse().join('/') : '—';

// Atalhos para a coordenação corrigir lançamentos de uma turma
function linksPedagogicos(serie) {
    if (!PODE_GERIR_PRAZOS() || serie.ano_letivo_status === 'encerrado') return '';
    const estilo = 'display:inline-block; text-decoration:none; margin-right:5px; padding:5px 10px; font-size:0.9em;';
    return `<a class="btn btn-primary" style="${estilo}" href="diario.html?turma=${serie.id}">📖 Diário</a>` +
        `<a class="btn btn-primary" style="${estilo}" href="agenda.html?turma=${serie.id}">🗓️ Agenda</a>`;
}

async function carregarPrazos() {
    const secao = document.getElementById('esc-prazos-secao');
    secao.style.display = PODE_GERIR_PRAZOS() ? 'block' : 'none';
    if (!PODE_GERIR_PRAZOS()) return;
    const select = document.getElementById('esc-prazos-ano');
    const anterior = select.value;
    const anos = ESCOLAR.anos.filter(a => a.status !== 'encerrado').sort((a, b) => a.ano - b.ano);
    select.innerHTML = anos.map(a => `<option value="${a.id}">${a.ano} (${ROTULO_STATUS_ANO[a.status]})</option>`).join('');
    if (anterior && anos.some(a => String(a.id) === anterior)) select.value = anterior;
    else { const ativo = anos.find(a => a.status === 'ativo'); if (ativo) select.value = ativo.id; }
    renderPrazos();
}

async function renderPrazos() {
    const anoId = document.getElementById('esc-prazos-ano').value;
    if (!anoId) { document.getElementById('esc-prazos-tabela').innerHTML = '<p style="color:#999;">Cadastre um ano letivo</p>'; return; }
    const [prazos, professores, turmas] = await Promise.all([api(`/anos-letivos/${anoId}/prazos`), api('/professores'), api(`/series?ano_letivo_id=${anoId}`)]);
    const existentes = new Map(((prazos.corpo && prazos.corpo.prazos) || []).map(p => [p.bimestre, p]));
    const campo = (b, nome, valor) => `<input type="date" data-prazo="${b}" data-campo="${nome}" value="${valor || ''}">`;
    const linhas = [1, 2, 3, 4].map(b => {
        const p = existentes.get(b) || {};
        return [`${b}º bimestre`, campo(b, 'periodo_inicio', p.periodo_inicio), campo(b, 'periodo_fim', p.periodo_fim),
            campo(b, 'lancamento_inicio', p.lancamento_inicio), campo(b, 'lancamento_fim', p.lancamento_fim)];
    });
    document.getElementById('esc-prazos-tabela').innerHTML = tabela(['Bimestre', 'Aulas: início', 'Aulas: fim', 'Lançamento abre', 'Lançamento fecha'], linhas);

    document.getElementById('esc-reab-professor').innerHTML = '<option value="">Todos os professores</option>' +
        (professores.corpo || []).map(p => `<option value="${p.id}">${escaparHtml(p.nome)}</option>`).join('');
    document.getElementById('esc-reab-turma').innerHTML = '<option value="">Todas as turmas</option>' +
        (turmas.corpo || []).map(t => `<option value="${t.id}">${escaparHtml(t.nome)}</option>`).join('');

    const hoje = new Date().toISOString().slice(0, 10);
    document.getElementById('esc-reaberturas').innerHTML = '<h4 style="margin-bottom:6px;">Reaberturas</h4>' + tabela(
        ['Bimestre', 'Professor', 'Turma', 'Até', 'Motivo', 'Situação', 'Ação'],
        ((prazos.corpo && prazos.corpo.reaberturas) || []).map(r => {
            const vigente = !r.revogada && r.ate >= hoje;
            return [`${r.bimestre}º`, escaparHtml(r.professor_nome || 'Todos'), escaparHtml(r.serie_nome || 'Todas'), dataBr(r.ate),
                escaparHtml(r.motivo || ''), r.revogada ? 'Encerrada' : (vigente ? '<strong>Vigente</strong>' : 'Expirada'),
                vigente ? botao('Encerrar reabertura', 'reab-revogar', r.id, '', 'btn-danger') : ''];
        }));
}

function coletarPrazos() {
    const porBimestre = {};
    document.querySelectorAll('#esc-prazos-tabela input[data-prazo]').forEach(i => {
        (porBimestre[i.dataset.prazo] = porBimestre[i.dataset.prazo] || { bimestre: parseInt(i.dataset.prazo) })[i.dataset.campo] = i.value;
    });
    return Object.values(porBimestre).filter(p => p.periodo_inicio || p.periodo_fim || p.lancamento_inicio || p.lancamento_fim);
}

async function salvarPrazos() {
    const anoId = document.getElementById('esc-prazos-ano').value;
    const prazos = coletarPrazos();
    if (!prazos.length) return alert('Preencha ao menos um bimestre.');
    if (avisar(await api(`/anos-letivos/${anoId}/prazos`, { method: 'PUT', body: JSON.stringify({ prazos }) }), 'Prazos salvos')) renderPrazos();
}

async function gerarPrazos() {
    const anoId = document.getElementById('esc-prazos-ano').value;
    const existentes = document.querySelectorAll('#esc-prazos-tabela input[data-prazo]:not([value=""])').length > 0;
    if (existentes && !confirm('Já há prazos preenchidos. Substituir pelos prazos gerados a partir das datas do ano letivo?')) return;
    const res = await api(`/anos-letivos/${anoId}/prazos/gerar`, { method: 'POST', body: JSON.stringify({
        dias_extra: parseInt(document.getElementById('esc-prazos-extra').value || '7'), substituir: existentes }) });
    if (avisar(res, 'Prazos gerados')) renderPrazos();
}

async function reabrirPrazo(evento) {
    evento.preventDefault();
    const valor = id => document.getElementById(id).value;
    const res = await api(`/anos-letivos/${valor('esc-prazos-ano')}/reaberturas`, { method: 'POST', body: JSON.stringify({
        bimestre: parseInt(valor('esc-reab-bimestre')), professor_id: valor('esc-reab-professor') || null,
        serie_id: valor('esc-reab-turma') || null, ate: valor('esc-reab-ate'), motivo: valor('esc-reab-motivo').trim() }) });
    if (avisar(res, 'Prazo reaberto')) { document.getElementById('esc-form-reabertura').reset(); renderPrazos(); }
}

// ===== ANO LETIVO, NÍVEIS E GRADE =====

function periodo(a) {
    const f = d => d ? d.split('-').reverse().join('/') : '—';
    return a.data_inicio || a.data_fim ? `${f(a.data_inicio)} a ${f(a.data_fim)}` : 'Não definido';
}

async function carregarAnoLetivo() {
    await carregarAuxiliaresTurma();
    const linhas = ESCOLAR.anos.map(a => {
        const outros = ESCOLAR.anos.filter(o => o.id !== a.id);
        let acoes = botao('Resultados', 'resultados', a.id);
        if (a.status === 'planejado') acoes += botao('Ativar', 'ativar', a.id, '', 'btn-primary');
        if (a.status === 'ativo') acoes += botao('Encerrar ano', 'encerrar', a.id, '', 'btn-danger');
        if (a.status !== 'encerrado' && outros.length) {
            acoes += `<select data-origem="${a.id}" style="padding:4px;">${outros.map(o => `<option value="${o.id}">${o.ano}</option>`).join('')}</select>` +
                botao('Copiar turmas', 'copiar', a.id);
        }
        return [`<strong>${a.ano}</strong>`, periodo(a), ROTULO_STATUS_ANO[a.status], a.total_turmas, a.total_matriculas_ativas, acoes];
    });
    document.getElementById('esc-lista-anos').innerHTML = tabela(['Ano', 'Período', 'Situação', 'Turmas', 'Matrículas ativas', 'Ações'], linhas);
    renderNiveis();
    renderGrade();
    carregarPrazos();
}

function renderNiveis() {
    const linhas = ESCOLAR.niveis.map(n => [
        n.ordem, escaparHtml(n.nome), n.promocao_automatica ? 'Sim' : 'Não', n.ativo ? 'Sim' : 'Não',
        botao(n.promocao_automatica ? 'Desligar promoção automática' : 'Ligar promoção automática', 'nivel-auto', n.id) +
        botao(n.ativo ? 'Desativar' : 'Ativar', 'nivel-ativo', n.id)]);
    document.getElementById('esc-lista-niveis').innerHTML = tabela(['Ordem', 'Nível', 'Promoção automática', 'Ativo', 'Ações'], linhas);
    const select = document.getElementById('esc-grade-nivel');
    const atual = parseInt(select.value) || null;
    preencherSelectNiveis(select, atual);
}

async function renderGrade() {
    const nivelId = parseInt(document.getElementById('esc-grade-nivel').value);
    const alvo = document.getElementById('esc-grade-disciplinas');
    if (!nivelId) { alvo.innerHTML = ''; return; }
    const grade = await api(`/niveis/${nivelId}/grade`);
    const marcadas = new Map((grade.corpo || []).map(g => [g.disciplina_id, g.carga_horaria]));
    alvo.innerHTML = ESCOLAR.disciplinas.map(d => `<div style="margin: 4px 0;">
        <label><input type="checkbox" data-disciplina="${d.id}" ${marcadas.has(d.id) ? 'checked' : ''}> ${escaparHtml(d.nome)}</label>
        <input type="number" data-carga="${d.id}" min="0" placeholder="Carga horária" value="${marcadas.get(d.id) || ''}" style="width: 130px; margin-left: 10px;">
    </div>`).join('') || '<p style="color:#999;">Cadastre disciplinas primeiro</p>';
}

async function salvarGrade() {
    const nivelId = parseInt(document.getElementById('esc-grade-nivel').value);
    if (!nivelId) return;
    const disciplinas = [...document.querySelectorAll('#esc-grade-disciplinas input[data-disciplina]:checked')].map(c => {
        const carga = document.querySelector(`#esc-grade-disciplinas input[data-carga="${c.dataset.disciplina}"]`).value;
        return { disciplina_id: parseInt(c.dataset.disciplina), carga_horaria: carga ? parseInt(carga) : null };
    });
    avisar(await api(`/niveis/${nivelId}/grade`, { method: 'PUT', body: JSON.stringify({ disciplinas }) }), 'Grade salva');
}

async function mostrarResultados(anoId) {
    const alvo = document.getElementById('esc-resultados');
    alvo.innerHTML = '<p>Calculando...</p>';
    const res = await api(`/anos-letivos/${anoId}/resultados`);
    if (!res.ok) { alvo.innerHTML = ''; avisar(res); return; }
    const linhas = res.corpo.map(r => {
        const detalhes = [...r.pendencias, ...r.motivos].map(escaparHtml).join('<br>') || '—';
        const manual = r.manual ? ` <small title="${escaparHtml(r.motivo_manual || '')}">(decisão do conselho)</small>` : '';
        const decidir = ['cursando'].includes(r.status) || r.resultado === 'pendente'
            ? botao('Decisão do conselho', 'decidir', r.matricula_id) : '';
        return [escaparHtml(r.aluno_nome), escaparHtml(r.serie_nome || ''), `<strong>${ROTULO_RESULTADO[r.resultado] || r.resultado}</strong>${manual}`,
            r.media_geral == null ? '—' : r.media_geral, r.frequencia_percentual == null ? '—' : r.frequencia_percentual + '%', detalhes, decidir];
    });
    alvo.innerHTML = '<h3>Resultados do ano</h3>' + tabela(['Aluno', 'Turma', 'Resultado', 'Média', 'Frequência', 'Pendências / motivos', 'Ação'], linhas);
}

async function aoClicarAnoLetivo(evento) {
    const alvo = evento.target.closest('[data-acao]');
    if (!alvo) return;
    const { acao, id } = alvo.dataset;
    if (acao === 'resultados') return mostrarResultados(id);
    if (acao === 'ativar') {
        if (avisar(await api(`/anos-letivos/${id}/ativar`, { method: 'POST' }), 'Ano ativado')) carregarAnoLetivo();
    } else if (acao === 'copiar') {
        const origem = document.querySelector(`select[data-origem="${id}"]`).value;
        if (avisar(await api(`/anos-letivos/${id}/copiar-turmas`, { method: 'POST', body: JSON.stringify({ ano_letivo_origem_id: parseInt(origem), copiar_professores: true }) }), 'Turmas copiadas')) carregarAnoLetivo();
    } else if (acao === 'encerrar') {
        if (!confirm('Encerrar o ano letivo? O resultado de cada aluno será calculado e o histórico do ano será gravado. Depois disso, não é mais possível lançar notas e faltas neste ano.')) return;
        let res = await api(`/anos-letivos/${id}/encerrar`, { method: 'POST', body: JSON.stringify({}) });
        if (res.status === 409 && res.corpo.pendencias) {
            const lista = res.corpo.pendencias.slice(0, 15).map(p => `• ${p.aluno_nome}: ${p.pendencias[0]}`).join('\n');
            if (!confirm(`${res.corpo.erro}\n\n${lista}\n\nEncerrar mesmo assim? Esses alunos ficarão sem resultado até a decisão do conselho de classe.`)) return;
            res = await api(`/anos-letivos/${id}/encerrar`, { method: 'POST', body: JSON.stringify({ forcar: true }) });
        }
        if (avisar(res, 'Ano encerrado')) { carregarAnoLetivo(); mostrarResultados(id); }
    } else if (acao === 'decidir') {
        const resultado = (prompt('Decisão do conselho de classe: digite "aprovado" ou "reprovado"') || '').trim().toLowerCase();
        if (!resultado) return;
        const motivo = prompt('Motivo da decisão (obrigatório):');
        if (!motivo) return;
        const res = await api(`/matriculas/${id}/resultado`, { method: 'PUT', body: JSON.stringify({ resultado, motivo }) });
        if (avisar(res, 'Resultado registrado')) { const anoAtivo = ESCOLAR.anos.find(a => a.status !== 'planejado'); if (anoAtivo) mostrarResultados(anoAtivo.id); }
    } else if (acao === 'reab-revogar') {
        if (!confirm('Encerrar esta reabertura? O professor volta a ficar sujeito ao prazo.')) return;
        if (avisar(await api(`/reaberturas/${id}`, { method: 'DELETE' }), 'Reabertura encerrada')) renderPrazos();
    } else if (acao === 'nivel-auto' || acao === 'nivel-ativo') {
        const nivel = ESCOLAR.niveis.find(n => n.id === parseInt(id));
        const corpo = acao === 'nivel-auto' ? { promocao_automatica: !nivel.promocao_automatica } : { ativo: !nivel.ativo };
        if (avisar(await api(`/niveis/${id}`, { method: 'PUT', body: JSON.stringify(corpo) }), 'Nível atualizado')) carregarAnoLetivo();
    }
}

// ===== REMATRÍCULA =====

async function carregarRematricula() {
    await carregarAuxiliaresTurma();
    const select = document.getElementById('esc-remat-ano');
    const abertos = ESCOLAR.anos.filter(a => a.status !== 'encerrado').sort((a, b) => b.ano - a.ano);
    select.innerHTML = abertos.map(a => `<option value="${a.id}">${a.ano} (${ROTULO_STATUS_ANO[a.status]})</option>`).join('');
}

async function gerarPrevia() {
    const anoId = document.getElementById('esc-remat-ano').value;
    if (!anoId) return alert('Cadastre o ano letivo de destino primeiro.');
    const res = await api(`/rematriculas/previa?ano_letivo_id=${anoId}`);
    if (!res.ok) return avisar(res);
    const linhas = res.corpo.map(i => {
        const destino = i.concluira ? 'Conclui a escola' : (i.turma_sugerida ? `${escaparHtml(i.nivel_destino)} → <strong>${escaparHtml(i.turma_sugerida)}</strong>` : (i.nivel_destino ? escaparHtml(i.nivel_destino) : '—'));
        return [escaparHtml(i.aluno_nome), i.turma_origem ? `${escaparHtml(i.turma_origem)} (${i.ano_origem})` : '—',
            ROTULO_RESULTADO[i.resultado] || '—', destino, escaparHtml(i.observacao || ''),
            i.pode_confirmar ? botao('Confirmar', 'rematricular', i.aluno_id, '', 'btn-primary') : ''];
    });
    document.getElementById('esc-remat-lista').innerHTML = tabela(['Aluno', 'Turma de origem', 'Resultado', 'Destino', 'Observação', 'Ação'], linhas);
}

async function aoClicarRematricula(evento) {
    const alvo = evento.target.closest('[data-acao="rematricular"]');
    if (!alvo) return;
    const res = await api('/rematriculas', { method: 'POST', body: JSON.stringify({
        aluno_id: parseInt(alvo.dataset.id), ano_letivo_id: parseInt(document.getElementById('esc-remat-ano').value),
        permitir_excedente: document.getElementById('esc-remat-excedente').checked }) });
    if (res.ok) alert('✅ ' + (res.corpo.concluido ? res.corpo.mensagem : `Rematriculado em ${res.corpo.serie_nome}`));
    else avisar(res);
    gerarPrevia();
}

async function confirmarTodos() {
    const anoId = parseInt(document.getElementById('esc-remat-ano').value);
    if (!anoId || !confirm('Confirmar a rematrícula de todos os alunos aptos? Eles passarão para as novas turmas.')) return;
    const res = await api('/rematriculas/lote', { method: 'POST', body: JSON.stringify({
        ano_letivo_id: anoId, permitir_excedente: document.getElementById('esc-remat-excedente').checked }) });
    if (!res.ok) return avisar(res);
    const falhas = res.corpo.resultados.filter(r => !r.ok).map(r => `Aluno ${r.aluno_id}: ${r.erro}`);
    alert(`✅ ${res.corpo.confirmadas} rematrícula(s) confirmada(s).` + (falhas.length ? `\n\nFalhas:\n${falhas.join('\n')}` : ''));
    gerarPrevia();
}

// ===== FICHA DO ALUNO =====

async function carregarFicha() {
    await carregarAuxiliaresTurma();
    document.getElementById('esc-lista-disciplinas').innerHTML = ESCOLAR.disciplinas.map(d => `<option value="${escaparHtml(d.nome)}">`).join('');
    const res = await api('/alunos?situacao=todos');
    const select = document.getElementById('esc-ficha-aluno');
    select.innerHTML = '<option value="">Selecione o aluno</option>' + (res.corpo || []).map(a =>
        `<option value="${a.id}">${escaparHtml(a.nome)} — ${escaparHtml(a.matricula)}${a.situacao !== 'ativo' ? ' (' + (ROTULO_RESULTADO[a.situacao] || a.situacao) + ')' : ''}</option>`).join('');
    if (ESCOLAR.alunoFicha) { select.value = ESCOLAR.alunoFicha; selecionarAluno(); }
}

async function selecionarAluno() {
    const alunoId = parseInt(document.getElementById('esc-ficha-aluno').value);
    ESCOLAR.alunoFicha = alunoId || null;
    document.getElementById('esc-ficha-corpo').style.display = alunoId ? 'block' : 'none';
    if (!alunoId) return;
    cancelarEdicaoHistorico();
    const [matriculas, responsaveis, historico] = await Promise.all([
        api(`/alunos/${alunoId}/matriculas`), api(`/alunos/${alunoId}/responsaveis`), api(`/alunos/${alunoId}/historico`)]);

    document.getElementById('esc-ficha-matriculas').innerHTML = tabela(['Ano', 'Turma', 'Nível', 'Tipo', 'Situação', 'Média', 'Freq.', 'Ação'],
        (matriculas.corpo || []).map(m => [m.ano, escaparHtml(m.serie_nome || ''), escaparHtml(m.nivel_nome || '—'), m.tipo === 'rematricula' ? 'Rematrícula' : 'Matrícula',
            ROTULO_RESULTADO[m.status] || m.status, m.media_geral ?? '—', m.frequencia_percentual == null ? '—' : m.frequencia_percentual + '%',
            m.status === 'cursando' ? botao('Transferido', 'situacao-transferido', m.id) + botao('Desistente', 'situacao-desistente', m.id) : '']));

    document.getElementById('esc-ficha-responsaveis').innerHTML = tabela(['Nome', 'CPF', 'Parentesco', 'Telefone', 'Principal', 'Financeiro', 'Ação'],
        (responsaveis.corpo || []).map(r => [escaparHtml(r.nome), escaparHtml(r.cpf || '—'), ROTULO_PARENTESCO[r.parentesco] || '—', escaparHtml(r.telefone || '—'),
            r.principal ? 'Sim' : 'Não', r.financeiro ? 'Sim' : 'Não',
            (r.principal ? '' : botao('Tornar principal', 'resp-principal', r.id)) + botao('Remover', 'resp-remover', r.id, '', 'btn-danger')]));

    const anos = (historico.corpo && historico.corpo.anos) || [];
    ESCOLAR.historicos = anos;
    document.getElementById('esc-ficha-historico').innerHTML = anos.length ? anos.map(h => `
        <div style="border: 1px solid #ddd; border-radius: 6px; padding: 10px; margin-bottom: 10px;">
            <strong>${h.ano} — ${escaparHtml(h.serie_nome)}</strong> · ${escaparHtml(h.escola || '')} ${h.cidade_uf ? '(' + escaparHtml(h.cidade_uf) + ')' : ''}
            · <em>${ROTULO_RESULTADO[h.resultado] || h.resultado}</em> · origem: ${h.origem}
            · média ${h.media_geral ?? '—'} · frequência ${h.frequencia_percentual == null ? '—' : h.frequencia_percentual + '%'}
            ${tabela(['Disciplina', '1º Bim', '2º Bim', '3º Bim', '4º Bim', 'Média final'], h.disciplinas.map(d => [escaparHtml(d.disciplina), d.b1 ?? '—', d.b2 ?? '—', d.b3 ?? '—', d.b4 ?? '—', `<strong>${d.media_final ?? '—'}</strong>`]))}
            ${h.id ? botao('Editar', 'hist-editar', h.id) + botao('Excluir', 'hist-excluir', h.id, '', 'btn-danger') : ''}
        </div>`).join('') : '<p style="color:#999;">Nenhum ano registrado</p>';
    if (!document.querySelector('#esc-hist-disciplinas .esc-disc')) adicionarLinhaDisciplina();
}

function adicionarLinhaDisciplina(d = {}) {
    const linha = document.createElement('div');
    linha.className = 'esc-disc';
    linha.style.cssText = 'display:flex; gap:6px; margin-bottom:6px; flex-wrap:wrap;';
    const nota = (campo, rotulo) => `<input type="number" data-campo="${campo}" min="0" max="10" step="0.1" placeholder="${rotulo}" value="${d[campo] ?? ''}" style="width:80px;">`;
    linha.innerHTML = `<input type="text" data-campo="disciplina" list="esc-lista-disciplinas" placeholder="Disciplina" maxlength="100" value="${escaparHtml(d.disciplina || '')}" style="flex:1; min-width:160px;">` +
        nota('b1', '1º Bim') + nota('b2', '2º Bim') + nota('b3', '3º Bim') + nota('b4', '4º Bim') + nota('media_final', 'Média') +
        '<button type="button" class="btn btn-danger" style="padding:4px 10px;" data-remover-disc>✕</button>';
    document.getElementById('esc-hist-disciplinas').appendChild(linha);
}

function coletarHistorico() {
    const numero = id => { const v = document.getElementById(id).value; return v === '' ? null : parseFloat(v); };
    const disciplinas = [...document.querySelectorAll('#esc-hist-disciplinas .esc-disc')].map(l => {
        const item = {};
        l.querySelectorAll('[data-campo]').forEach(i => { item[i.dataset.campo] = i.type === 'number' ? (i.value === '' ? null : parseFloat(i.value)) : i.value.trim(); });
        return item;
    }).filter(d => d.disciplina);
    return {
        ano: parseInt(document.getElementById('esc-hist-ano').value), serie_nome: document.getElementById('esc-hist-serie').value.trim(),
        resultado: document.getElementById('esc-hist-resultado').value, escola: document.getElementById('esc-hist-escola').value.trim(),
        cidade_uf: document.getElementById('esc-hist-cidade').value.trim(), frequencia_percentual: numero('esc-hist-freq'),
        observacao: document.getElementById('esc-hist-obs').value.trim(), disciplinas
    };
}

function editarHistorico(id) {
    const h = (ESCOLAR.historicos || []).find(x => x.id === parseInt(id));
    if (!h) return;
    ESCOLAR.historicoEditando = h.id;
    document.getElementById('esc-hist-titulo').textContent = `Editando histórico de ${h.ano}`;
    document.getElementById('esc-hist-ano').value = h.ano;
    document.getElementById('esc-hist-serie').value = h.serie_nome;
    document.getElementById('esc-hist-resultado').value = ['aprovado', 'reprovado', 'transferido'].includes(h.resultado) ? h.resultado : 'aprovado';
    document.getElementById('esc-hist-escola').value = h.escola || '';
    document.getElementById('esc-hist-cidade').value = h.cidade_uf || '';
    document.getElementById('esc-hist-freq').value = h.frequencia_percentual ?? '';
    document.getElementById('esc-hist-obs').value = h.observacao || '';
    document.getElementById('esc-hist-disciplinas').innerHTML = '';
    (h.disciplinas.length ? h.disciplinas : [{}]).forEach(adicionarLinhaDisciplina);
    document.getElementById('esc-hist-cancelar').style.display = 'inline-block';
    document.getElementById('esc-form-hist').scrollIntoView({ behavior: 'smooth' });
}

function cancelarEdicaoHistorico() {
    ESCOLAR.historicoEditando = null;
    document.getElementById('esc-hist-titulo').textContent = 'Registrar Ano Anterior (retroativo)';
    document.getElementById('esc-form-hist').reset();
    document.getElementById('esc-hist-disciplinas').innerHTML = '';
    document.getElementById('esc-hist-cancelar').style.display = 'none';
}

async function salvarHistorico(evento) {
    evento.preventDefault();
    const alunoId = ESCOLAR.alunoFicha;
    const corpo = JSON.stringify(coletarHistorico());
    const edicao = ESCOLAR.historicoEditando;
    const res = await api(edicao ? `/alunos/${alunoId}/historico/${edicao}` : `/alunos/${alunoId}/historico`, { method: edicao ? 'PUT' : 'POST', body: corpo });
    if (avisar(res, 'Histórico salvo')) { cancelarEdicaoHistorico(); selecionarAluno(); }
}

async function aoClicarFicha(evento) {
    const remover = evento.target.closest('[data-remover-disc]');
    if (remover) { remover.closest('.esc-disc').remove(); return; }
    const alvo = evento.target.closest('[data-acao]');
    if (!alvo) return;
    const { acao, id } = alvo.dataset;
    const alunoId = ESCOLAR.alunoFicha;
    if (acao === 'hist-editar') return editarHistorico(id);
    if (acao === 'hist-excluir') {
        if (!confirm('Excluir este ano do histórico escolar?')) return;
        if (avisar(await api(`/alunos/${alunoId}/historico/${id}`, { method: 'DELETE' }), 'Histórico excluído')) selecionarAluno();
    } else if (acao === 'resp-remover') {
        if (!confirm('Desvincular este responsável do aluno?')) return;
        if (avisar(await api(`/alunos/${alunoId}/responsaveis/${id}`, { method: 'DELETE' }), 'Removido')) selecionarAluno();
    } else if (acao === 'resp-principal') {
        if (avisar(await api(`/alunos/${alunoId}/responsaveis/${id}`, { method: 'PUT', body: JSON.stringify({ principal: true }) }), 'Atualizado')) selecionarAluno();
    } else if (acao.startsWith('situacao-')) {
        const situacao = acao.replace('situacao-', '');
        const motivo = prompt(`Motivo (${situacao}):`) || '';
        if (!confirm(`Marcar o aluno como ${situacao}? Ele deixará de aparecer como ativo.`)) return;
        if (avisar(await api(`/matriculas/${id}/situacao`, { method: 'POST', body: JSON.stringify({ situacao, motivo }) }), 'Situação registrada')) { carregarFicha(); }
    }
}

async function salvarResponsavel(evento) {
    evento.preventDefault();
    const valor = id => document.getElementById(id).value.trim();
    const res = await api(`/alunos/${ESCOLAR.alunoFicha}/responsaveis`, { method: 'POST', body: JSON.stringify({
        nome: valor('esc-resp-nome'), cpf: valor('esc-resp-cpf'), parentesco: valor('esc-resp-parentesco'),
        telefone: valor('esc-resp-telefone'), email: valor('esc-resp-email'),
        principal: document.getElementById('esc-resp-principal').checked, financeiro: document.getElementById('esc-resp-financeiro').checked }) });
    if (avisar(res, 'Responsável vinculado')) { document.getElementById('esc-form-resp').reset(); selecionarAluno(); }
}

// ===== INICIALIZAÇÃO =====

function iniciarTelasEscolares() {
    injetarAbas();
    const porId = id => document.getElementById(id);
    if (!porId('ano-letivo')) return;

    porId('esc-form-ano').onsubmit = async e => {
        e.preventDefault();
        const res = await api('/anos-letivos', { method: 'POST', body: JSON.stringify({
            ano: parseInt(porId('esc-ano').value), data_inicio: porId('esc-ano-inicio').value, data_fim: porId('esc-ano-fim').value }) });
        if (avisar(res, 'Ano letivo criado')) { porId('esc-form-ano').reset(); carregarAnoLetivo(); }
    };
    porId('esc-form-nivel').onsubmit = async e => {
        e.preventDefault();
        const res = await api('/niveis', { method: 'POST', body: JSON.stringify({
            nome: porId('esc-nivel-nome').value.trim(), ordem: parseInt(porId('esc-nivel-ordem').value), promocao_automatica: porId('esc-nivel-auto').checked }) });
        if (avisar(res, 'Nível adicionado')) { porId('esc-form-nivel').reset(); carregarAnoLetivo(); }
    };
    porId('ano-letivo').addEventListener('click', aoClicarAnoLetivo);
    porId('esc-grade-nivel').onchange = renderGrade;
    porId('esc-grade-salvar').onclick = salvarGrade;
    porId('esc-prazos-ano').onchange = renderPrazos;
    porId('esc-prazos-salvar').onclick = salvarPrazos;
    porId('esc-prazos-gerar').onclick = gerarPrazos;
    porId('esc-form-reabertura').onsubmit = reabrirPrazo;

    porId('esc-remat-previa').onclick = gerarPrevia;
    porId('esc-remat-todos').onclick = confirmarTodos;
    porId('rematricula').addEventListener('click', aoClicarRematricula);

    porId('esc-ficha-aluno').onchange = selecionarAluno;
    porId('esc-form-resp').onsubmit = salvarResponsavel;
    porId('esc-form-hist').onsubmit = salvarHistorico;
    porId('esc-hist-add').onclick = () => adicionarLinhaDisciplina();
    porId('esc-hist-cancelar').onclick = cancelarEdicaoHistorico;
    porId('ficha').addEventListener('click', aoClicarFicha);

    carregarAuxiliaresTurma();
}

iniciarTelasEscolares();
