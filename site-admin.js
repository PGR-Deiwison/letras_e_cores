// Aba "Site" do painel: eventos e equipe de apoio que aparecem nas páginas públicas.
// Os professores entram sozinhos na página Equipe a partir do cadastro (campo "No site, mostrar").
// Depende de API_URL, fetchComToken, escaparHtml, dataBR e PAPEL_ATUAL (painel-admin.html)
// e de api, avisar, tabela e botao (escolar.js).

const SITE = { eventos: [], apoio: [], eventoEditando: null, apoioEditando: null };
const PODE_GERIR_APOIO = () => ['administrador', 'secretaria'].includes(PAPEL_ATUAL);

const HTML_ABA_SITE = `
    <h3>🌐 Conteúdo do site</h3>
    <p style="color:#666; margin-bottom:20px;">
        O que for cadastrado aqui aparece no site da escola, nas páginas <a href="eventos.html" target="_blank">Eventos</a>
        e <a href="equipe.html" target="_blank">Equipe</a>. Os professores entram na página Equipe sozinhos, pelo cadastro
        de professores (campo <strong>"No site, mostrar"</strong>), só com o primeiro nome e a turma ou matéria.
    </p>

    <div class="form-section">
        <h3 id="site-evento-titulo">Novo evento</h3>
        <form id="site-form-evento">
            <div class="form-row">
                <div class="form-group"><label>Título *</label><input type="text" id="site-evento-nome" maxlength="120" required></div>
                <div class="form-group"><label>Data *</label><input type="date" id="site-evento-data" required></div>
            </div>
            <div class="form-row">
                <div class="form-group"><label>Horário</label><input type="text" id="site-evento-horario" maxlength="60" placeholder="Ex.: 15h às 18h"></div>
                <div class="form-group"><label>Descrição</label><input type="text" id="site-evento-descricao" maxlength="600"></div>
            </div>
            <button type="submit" class="btn btn-primary" id="site-evento-salvar">Publicar evento</button>
            <button type="button" class="btn btn-secondary" id="site-evento-cancelar" style="display:none;">Cancelar edição</button>
        </form>
        <p style="color:#666; font-size:0.9em; margin-top:10px;">Eventos com data já passada saem do site sozinhos.</p>
    </div>
    <h3>Eventos cadastrados</h3>
    <div id="site-lista-eventos"><p style="color:#999;">Carregando...</p></div>

    <div class="form-section" id="site-apoio-form-secao" style="margin-top:30px;">
        <h3 id="site-apoio-titulo">Adicionar à equipe de apoio</h3>
        <form id="site-form-apoio">
            <div class="form-row">
                <div class="form-group"><label>Nome *</label><input type="text" id="site-apoio-nome" maxlength="150" required></div>
                <div class="form-group"><label>Função *</label><input type="text" id="site-apoio-funcao" maxlength="80" required placeholder="Ex.: Auxiliar de Sala"></div>
            </div>
            <button type="submit" class="btn btn-primary" id="site-apoio-salvar">Adicionar</button>
            <button type="button" class="btn btn-secondary" id="site-apoio-cancelar" style="display:none;">Cancelar edição</button>
        </form>
        <p style="color:#666; font-size:0.9em; margin-top:10px;">No site aparece só o primeiro nome e a função.</p>
    </div>
    <h3 style="margin-top:20px;">Equipe de apoio</h3>
    <div id="site-lista-apoio"><p style="color:#999;">Carregando...</p></div>`;

function injetarAbaSite() {
    const abas = document.querySelector('.main-content > .nav-tabs');
    const painelUsuarios = document.getElementById('usuarios');
    if (!abas || !painelUsuarios) return;
    const b = document.createElement('button');
    b.dataset.aba = 'site';
    b.textContent = '🌐 Site';
    b.onclick = () => mostrarAba('site');
    abas.insertBefore(b, abas.querySelector('[data-aba="usuarios"]'));
    const painel = document.createElement('div');
    painel.id = 'site';
    painel.className = 'tab-pane';
    painel.innerHTML = HTML_ABA_SITE;
    painelUsuarios.parentNode.insertBefore(painel, painelUsuarios);
    if (typeof aplicarAbasPermitidas === 'function') aplicarAbasPermitidas();

    document.getElementById('site-form-evento').onsubmit = salvarEvento;
    document.getElementById('site-evento-cancelar').onclick = () => editarEvento(null);
    document.getElementById('site-form-apoio').onsubmit = salvarApoio;
    document.getElementById('site-apoio-cancelar').onclick = () => editarApoio(null);
    painel.addEventListener('click', aoClicarSite);
}

async function carregarSite() {
    document.getElementById('site-apoio-form-secao').style.display = PODE_GERIR_APOIO() ? 'block' : 'none';
    const [eventos, apoio] = await Promise.all([api('/eventos'), api('/equipe-apoio')]);
    SITE.eventos = eventos.ok ? eventos.corpo : [];
    SITE.apoio = apoio.ok ? apoio.corpo : [];
    const hoje = new Date().toLocaleDateString('sv-SE');  // AAAA-MM-DD no fuso do navegador
    document.getElementById('site-lista-eventos').innerHTML = tabela(
        ['Data', 'Evento', 'Horário', 'No site?', 'Ações'],
        SITE.eventos.map(e => [dataBR(e.data), escaparHtml(e.titulo), escaparHtml(e.horario || '-'),
            e.data >= hoje ? '✅ Sim' : '⏳ Já passou',
            botao('✏️ Editar', 'editar-evento', e.id) + botao('🗑️ Excluir', 'excluir-evento', e.id, '', 'btn-danger')]));
    document.getElementById('site-lista-apoio').innerHTML = tabela(
        PODE_GERIR_APOIO() ? ['Nome', 'Função', 'Ações'] : ['Nome', 'Função'],
        SITE.apoio.map(m => [escaparHtml(m.nome), escaparHtml(m.funcao)].concat(PODE_GERIR_APOIO()
            ? [botao('✏️ Editar', 'editar-apoio', m.id) + botao('🗑️ Excluir', 'excluir-apoio', m.id, '', 'btn-danger')]
            : [])));
}

function editarEvento(evento) {
    SITE.eventoEditando = evento ? evento.id : null;
    document.getElementById('site-evento-nome').value = evento ? evento.titulo : '';
    document.getElementById('site-evento-data').value = evento ? String(evento.data).slice(0, 10) : '';
    document.getElementById('site-evento-horario').value = evento ? (evento.horario || '') : '';
    document.getElementById('site-evento-descricao').value = evento ? (evento.descricao || '') : '';
    document.getElementById('site-evento-titulo').textContent = evento ? 'Editar evento' : 'Novo evento';
    document.getElementById('site-evento-salvar').textContent = evento ? 'Salvar alterações' : 'Publicar evento';
    document.getElementById('site-evento-cancelar').style.display = evento ? 'inline-block' : 'none';
    if (evento) document.getElementById('site-form-evento').scrollIntoView({ behavior: 'smooth' });
}

function editarApoio(membro) {
    SITE.apoioEditando = membro ? membro.id : null;
    document.getElementById('site-apoio-nome').value = membro ? membro.nome : '';
    document.getElementById('site-apoio-funcao').value = membro ? membro.funcao : '';
    document.getElementById('site-apoio-titulo').textContent = membro ? 'Editar equipe de apoio' : 'Adicionar à equipe de apoio';
    document.getElementById('site-apoio-salvar').textContent = membro ? 'Salvar alterações' : 'Adicionar';
    document.getElementById('site-apoio-cancelar').style.display = membro ? 'inline-block' : 'none';
    if (membro) document.getElementById('site-form-apoio').scrollIntoView({ behavior: 'smooth' });
}

async function salvarEvento(e) {
    e.preventDefault();
    const corpo = JSON.stringify({
        titulo: document.getElementById('site-evento-nome').value,
        data: document.getElementById('site-evento-data').value,
        horario: document.getElementById('site-evento-horario').value,
        descricao: document.getElementById('site-evento-descricao').value
    });
    const id = SITE.eventoEditando;
    const r = await api(id ? `/eventos/${id}` : '/eventos', { method: id ? 'PUT' : 'POST', body: corpo });
    if (avisar(r, 'Evento salvo')) { editarEvento(null); carregarSite(); }
}

async function salvarApoio(e) {
    e.preventDefault();
    const corpo = JSON.stringify({
        nome: document.getElementById('site-apoio-nome').value,
        funcao: document.getElementById('site-apoio-funcao').value
    });
    const id = SITE.apoioEditando;
    const r = await api(id ? `/equipe-apoio/${id}` : '/equipe-apoio', { method: id ? 'PUT' : 'POST', body: corpo });
    if (avisar(r, 'Equipe de apoio salva')) { editarApoio(null); carregarSite(); }
}

async function aoClicarSite(e) {
    const alvo = e.target.closest('[data-acao]');
    if (!alvo) return;
    const id = Number(alvo.dataset.id);
    const acao = alvo.dataset.acao;
    if (acao === 'editar-evento') editarEvento(SITE.eventos.find(x => x.id === id));
    if (acao === 'editar-apoio') editarApoio(SITE.apoio.find(x => x.id === id));
    if (acao === 'excluir-evento' && confirm('Excluir este evento? Ele sai do site.')) {
        if (avisar(await api(`/eventos/${id}`, { method: 'DELETE' }), 'Evento excluído')) carregarSite();
    }
    if (acao === 'excluir-apoio' && confirm('Remover esta pessoa da equipe de apoio? Ela sai do site.')) {
        if (avisar(await api(`/equipe-apoio/${id}`, { method: 'DELETE' }), 'Removido')) carregarSite();
    }
}

injetarAbaSite();
