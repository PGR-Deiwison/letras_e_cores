// Páginas públicas Equipe e Eventos: o conteúdo vem do painel administrativo.
// Só chegam aqui dados públicos (primeiro nome, turma, matéria, função e eventos).

(function () {
    const MESES = ['JAN', 'FEV', 'MAR', 'ABR', 'MAI', 'JUN', 'JUL', 'AGO', 'SET', 'OUT', 'NOV', 'DEZ'];

    function el(tag, classe, texto) {
        const no = document.createElement(tag);
        if (classe) no.className = classe;
        if (texto != null) no.textContent = texto;
        return no;
    }

    function aviso(alvo, mensagem) {
        alvo.replaceChildren(el('p', 'site-aviso', mensagem));
    }

    async function buscar(caminho) {
        const resposta = await fetch(caminho, { headers: { Accept: 'application/json' } });
        if (!resposta.ok) throw new Error(`HTTP ${resposta.status}`);
        return resposta.json();
    }

    function cartaoMembro(nome, cargo) {
        const cartao = el('div', 'membro-card');
        const foto = el('div', 'membro-foto');
        const inicial = el('div', 'foto-placeholder', (nome || '?').charAt(0).toUpperCase());
        inicial.setAttribute('aria-hidden', 'true');
        foto.appendChild(inicial);
        const info = el('div', 'membro-info');
        info.append(el('h3', null, nome), el('p', 'cargo', cargo));
        cartao.append(foto, info);
        return cartao;
    }

    function preencherGrade(id, membros, vazio) {
        const alvo = document.getElementById(id);
        if (!alvo) return;
        if (!membros.length) { aviso(alvo, vazio); return; }
        alvo.replaceChildren(...membros);
    }

    async function carregarEquipe() {
        if (!document.getElementById('equipe-professores')) return;
        try {
            const equipe = await buscar('/api/site/equipe');
            preencherGrade('equipe-professores',
                equipe.professores.map(p => cartaoMembro(p.nome, p.turmas.join(', '))),
                'Em breve, nossos professores aparecerão aqui.');
            preencherGrade('equipe-especialistas',
                equipe.especialistas.map(p => cartaoMembro(p.nome, p.materias.join(', '))),
                'Em breve, nossos professores especialistas aparecerão aqui.');
            preencherGrade('equipe-apoio',
                equipe.apoio.map(p => cartaoMembro(p.nome, p.funcao)),
                'Em breve, nossa equipe de apoio aparecerá aqui.');
        } catch (e) {
            ['equipe-professores', 'equipe-especialistas', 'equipe-apoio'].forEach(id => {
                const alvo = document.getElementById(id);
                if (alvo) aviso(alvo, 'Não foi possível carregar a equipe agora. Tente novamente em instantes.');
            });
        }
    }

    function cartaoEvento(evento) {
        const [, mes, dia] = String(evento.data).split('-');
        const cartao = el('div', 'evento-card');
        const data = el('div', 'evento-data');
        data.append(el('span', 'dia', dia), el('span', 'mes', MESES[Number(mes) - 1] || ''));
        const info = el('div', 'evento-info');
        info.appendChild(el('h3', null, evento.titulo));
        if (evento.descricao) info.appendChild(el('p', null, evento.descricao));
        const [ano] = String(evento.data).split('-');
        info.appendChild(el('span', 'evento-horario',
            `📅 ${dia}/${mes}/${ano}` + (evento.horario ? ` · ${evento.horario}` : '')));
        cartao.append(data, info);
        return cartao;
    }

    async function carregarEventos() {
        const alvo = document.getElementById('lista-eventos');
        if (!alvo) return;
        try {
            const eventos = await buscar('/api/site/eventos');
            if (!eventos.length) {
                aviso(alvo, 'Nenhum evento agendado no momento. Volte em breve para conferir as novidades!');
                return;
            }
            alvo.replaceChildren(...eventos.map(cartaoEvento));
        } catch (e) {
            aviso(alvo, 'Não foi possível carregar os eventos agora. Tente novamente em instantes.');
        }
    }

    carregarEquipe();
    carregarEventos();
})();
