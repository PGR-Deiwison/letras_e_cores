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

    // Menu do celular: o botão ☰ abre e fecha a lista de páginas
    function iniciarMenu() {
        document.body.classList.add('js');
        const botao = document.querySelector('.menu-botao');
        const menu = document.getElementById('menu-principal');
        if (!botao || !menu) return;
        const alternar = abrir => {
            menu.classList.toggle('aberto', abrir);
            botao.setAttribute('aria-expanded', String(abrir));
            botao.setAttribute('aria-label', abrir ? 'Fechar menu' : 'Abrir menu');
        };
        botao.addEventListener('click', () => alternar(!menu.classList.contains('aberto')));
        document.addEventListener('keydown', e => { if (e.key === 'Escape') alternar(false); });
    }

    // Galeria: toca na foto e ela abre grande na mesma página
    function iniciarGaleria() {
        const links = document.querySelectorAll('.galeria-link');
        if (!links.length || typeof HTMLDialogElement === 'undefined') return;
        const janela = el('dialog', 'foto-ampliada');
        const fechar = el('button', null, '×');
        fechar.type = 'button';
        fechar.setAttribute('aria-label', 'Fechar foto');
        const imagem = el('img');
        const legenda = el('p');
        janela.append(fechar, imagem, legenda);
        document.body.appendChild(janela);
        fechar.addEventListener('click', () => janela.close());
        janela.addEventListener('click', e => { if (e.target === janela) janela.close(); });
        links.forEach(link => link.addEventListener('click', e => {
            e.preventDefault();
            const miniatura = link.querySelector('img');
            imagem.src = link.href;
            imagem.alt = miniatura ? miniatura.alt : '';
            const figcaption = link.closest('figure') && link.closest('figure').querySelector('figcaption');
            legenda.textContent = figcaption ? figcaption.textContent : '';
            janela.showModal();
        }));
    }

    iniciarMenu();
    iniciarGaleria();
    carregarEquipe();
    carregarEventos();
})();
