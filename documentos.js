// Documentos da escola (ficha individual, histórico escolar, boletim e declarações).
// Todos saem com a logo e os dados da escola, preenchidos com o que os professores lançaram.
// Uso: documento.html?tipo=ficha|historico|boletim|declaracao&aluno=ID[&ano=AAAA][&modelo=matricula]

const Documentos = (() => {
    const API = window.location.origin + '/api';
    const MESES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto',
        'setembro', 'outubro', 'novembro', 'dezembro'];
    const RESULTADOS = {
        aprovado: 'Aprovado(a)', reprovado: 'Reprovado(a)', transferido: 'Transferido(a)',
        desistente: 'Desistente', concluido: 'Concluído', em_andamento: 'Em andamento',
        pendente: 'Pendente', cursando: 'Cursando'
    };
    const PARENTESCOS = { mae: 'Mãe', pai: 'Pai', avo: 'Avó/Avô', tio: 'Tia/Tio', responsavel_legal: 'Responsável legal', outro: 'Responsável' };
    const TURNOS = { manha: 'Manhã', tarde: 'Tarde', integral: 'Integral' };

    // ===== utilitários =====
    const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const nota = v => (v === null || v === undefined || v === '') ? '–' : Number(v).toFixed(1).replace('.', ',');
    const pct = v => (v === null || v === undefined) ? '–' : `${String(v).replace('.', ',')}%`;
    const data = iso => iso ? String(iso).slice(0, 10).split('-').reverse().join('/') : '–';
    const resultado = r => RESULTADOS[r] || (r ? r.charAt(0).toUpperCase() + r.slice(1) : '–');
    const dataExtenso = (d = new Date()) => `${d.getDate()} de ${MESES[d.getMonth()]} de ${d.getFullYear()}`;

    async function api(caminho) {
        const token = localStorage.getItem('access_token');
        const resposta = await fetch(API + caminho, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
        const corpo = await resposta.json().catch(() => ({}));
        if (resposta.status === 401) throw new Error('Sua sessão expirou. Faça login novamente.');
        if (!resposta.ok) throw new Error(corpo.erro || 'Não foi possível carregar o documento.');
        return corpo;
    }

    let escolaCache = null;
    async function escola() {
        if (!escolaCache) escolaCache = await api('/escola');
        return escolaCache;
    }

    // ===== partes comuns =====
    function cabecalho(e, titulo, subtitulo = '') {
        const linha1 = [e.endereco, e.cidade_uf, e.cep && `CEP ${e.cep}`].filter(Boolean).join(' – ');
        const linha2 = [e.telefone && `Tel.: ${e.telefone}`, e.email].filter(Boolean).join(' · ');
        const linha3 = [e.cnpj && `CNPJ: ${e.cnpj}`, e.inep && `INEP: ${e.inep}`, e.autorizacao].filter(Boolean).join(' · ');
        return `
            <header class="doc-cabecalho">
                <img src="${esc(e.logo)}" alt="Logo ${esc(e.nome)}">
                <div>
                    <div class="doc-escola-nome">${esc(e.nome)}</div>
                    ${e.subtitulo ? `<div class="doc-escola-sub">${esc(e.subtitulo)}</div>` : ''}
                    <div class="doc-escola-dados">${[linha1, linha2, linha3].filter(Boolean).map(esc).join('<br>')}</div>
                </div>
            </header>
            <h2 class="doc-titulo">${esc(titulo)}</h2>
            ${subtitulo ? `<p class="doc-subtitulo">${esc(subtitulo)}</p>` : ''}`;
    }

    function rodape(e, assinaturas = ['Secretário(a) Escolar', 'Diretor(a)']) {
        return `
            <p class="doc-local-data">${esc(e.cidade_uf || '')}${e.cidade_uf ? ', ' : ''}${dataExtenso()}.</p>
            <div class="doc-assinaturas">${assinaturas.map(a => `<div>${esc(a)}</div>`).join('')}</div>
            <p class="doc-emissao">Documento emitido pelo sistema escolar em ${new Date().toLocaleString('pt-BR')}.</p>`;
    }

    function filiacao(responsaveis) {
        return (responsaveis || []).map(r => `${esc(r.nome)}${r.parentesco ? ` (${esc(PARENTESCOS[r.parentesco] || r.parentesco)})` : ''}`).join('; ') || '–';
    }

    function campo(rotulo, valor) {
        return `<div><span>${esc(rotulo)}</span>${valor || '–'}</div>`;
    }

    // Média parcial de um ano em andamento (média das médias das disciplinas com nota lançada)
    function mediaParcial(h) {
        const media = vs => { const v = vs.filter(x => x !== null && x !== undefined); return v.length ? v.reduce((s, x) => s + x, 0) / v.length : null; };
        return media((h.disciplinas || []).map(d => d.media_final ?? media([d.b1, d.b2, d.b3, d.b4])));
    }

    const classeNota = (v, media) => (v !== null && v !== undefined && v < media) ? 'doc-baixa' : '';

    // ===== FICHA INDIVIDUAL =====
    async function ficha(alunoId, ano) {
        const r = await api(`/alunos/${alunoId}/ficha${ano ? `?ano=${ano}` : ''}`);
        const { escola: e, aluno: a, ficha: f } = r;
        const media = f.media_aprovacao;
        const turma = f.matricula;

        const linhas = f.disciplinas.map(d => `
            <tr>
                <td>${esc(d.disciplina)}${d.professores.length ? `<span class="doc-det">${esc(d.professores.join(', '))}</span>` : ''}</td>
                ${d.bimestres.map(b => `<td class="${classeNota(b.nota, media)}">${nota(b.nota)}${
                    (b.avm !== null || b.avb !== null || b.rec !== null)
                        ? `<span class="doc-det">AVM ${nota(b.avm)} · AVB ${nota(b.avb)}${b.rec !== null ? ` · REC ${nota(b.rec)}` : ''}</span>` : ''}</td>`).join('')}
                <td class="${classeNota(d.media_final ?? d.media_parcial, media)}"><strong>${nota(d.media_final ?? d.media_parcial)}</strong>${d.media_final === null && d.media_parcial !== null ? '<span class="doc-det">parcial</span>' : ''}</td>
                <td class="${d.situacao === 'reprovado' ? 'doc-baixa' : d.situacao === 'aprovado' ? 'doc-ok' : ''}">${resultado(d.situacao)}</td>
            </tr>`).join('') || '<tr><td colspan="7">Nenhuma nota lançada ainda neste ano letivo.</td></tr>';

        const freq = f.frequencia.map(b => `
            <tr><td>${b.bimestre}º bimestre</td><td>${b.dias_letivos}</td><td>${b.presencas}</td>
                <td class="${b.faltas ? 'doc-baixa' : ''}">${b.faltas}</td><td>${pct(b.percentual)}</td></tr>`).join('');
        const ft = f.frequencia_total;

        const historico = f.historico.map(h => `
            <tr><td>${h.ano}</td><td>${esc(h.serie_nome)}</td><td>${esc(h.escola || e.nome)}</td>
                <td>${nota(h.media_geral)}</td><td>${pct(h.frequencia_percentual)}</td><td>${resultado(h.resultado)}</td></tr>`).join('');

        const obs = f.observacoes.length ? `<ul class="doc-lista">${f.observacoes.map(o =>
            `<li><strong>${esc(o.disciplina)} – ${o.bimestre}º bim.:</strong> ${esc(o.texto)}</li>`).join('')}</ul>` : '<p>Sem observações registradas.</p>';
        // Ano em andamento: notas que ainda faltam não são pendência, só aparecem depois do encerramento
        const avisos = [...f.motivos, ...(f.ano_status === 'encerrado' ? f.pendencias : [])];
        const pend = avisos.length ? `<ul class="doc-lista">${avisos.map(p => `<li>${esc(p)}</li>`).join('')}</ul>` : '';

        return {
            anos: f.anos_disponiveis, ano: f.ano,
            html: `
            ${cabecalho(e, 'Ficha Individual do Aluno', `Ano letivo ${f.ano}`)}
            <section class="doc-secao">
                <h3>Identificação</h3>
                <div class="doc-dados">
                    ${campo('Aluno(a)', `<strong>${esc(a.nome)}</strong>`)}
                    ${campo('Matrícula', esc(a.matricula))}
                    ${campo('Data de nascimento', data(a.data_nascimento))}
                    ${campo('Turma', esc(turma.serie_nome))}
                    ${campo('Nível', esc(turma.nivel_nome))}
                    ${campo('Turno', esc(TURNOS[turma.turno] || turma.turno))}
                    ${campo('Situação da matrícula', resultado(turma.status))}
                    ${a.cpf !== undefined ? campo('CPF', esc(a.cpf)) : ''}
                    ${campo('Filiação / responsáveis', filiacao(a.responsaveis))}
                </div>
            </section>
            <section class="doc-secao">
                <h3>Rendimento por disciplina</h3>
                <div class="doc-rolagem"><table class="doc-tabela">
                    <thead><tr><th>Disciplina</th><th>1º Bim</th><th>2º Bim</th><th>3º Bim</th><th>4º Bim</th><th>Média</th><th>Situação</th></tr></thead>
                    <tbody>${linhas}</tbody>
                </table></div>
                <p style="font-size:.8em;color:#666;margin:4px 0 0">Média para aprovação: ${nota(media)}. Notas em vermelho estão abaixo da média.</p>
            </section>
            <section class="doc-secao">
                <h3>Frequência</h3>
                <div class="doc-rolagem"><table class="doc-tabela">
                    <thead><tr><th>Período</th><th>Dias letivos</th><th>Presenças</th><th>Faltas</th><th>Frequência</th></tr></thead>
                    <tbody>${freq}</tbody>
                    <tfoot><tr><td>Total do ano</td><td>${ft.dias_letivos}</td><td>${ft.dias_letivos - ft.faltas}</td><td>${ft.faltas}</td><td>${pct(ft.percentual)}</td></tr></tfoot>
                </table></div>
            </section>
            <section class="doc-secao">
                <h3>Desempenho geral</h3>
                <div class="doc-resultado">
                    <div><span>Média geral${f.media_geral === null && f.media_geral_parcial !== null ? ' (parcial)' : ''}</span><strong>${nota(f.media_geral ?? f.media_geral_parcial)}</strong></div>
                    <div><span>Frequência</span><strong class="${ft.percentual !== null && ft.percentual < f.frequencia_minima ? 'doc-baixa' : ''}">${pct(ft.percentual)}</strong></div>
                    <div><span>Total de faltas</span><strong>${ft.faltas}</strong></div>
                    <div><span>Resultado</span><strong>${resultado(f.resultado)}</strong></div>
                </div>
                ${pend}
            </section>
            <section class="doc-secao"><h3>Observações dos professores</h3>${obs}</section>
            <section class="doc-secao">
                <h3>Histórico escolar</h3>
                <div class="doc-rolagem"><table class="doc-tabela">
                    <thead><tr><th>Ano</th><th>Série/Ano</th><th>Escola</th><th>Média</th><th>Frequência</th><th>Resultado</th></tr></thead>
                    <tbody>${historico || '<tr><td colspan="6">Sem registros.</td></tr>'}</tbody>
                </table></div>
            </section>
            ${rodape(e, ['Professor(a) / Coordenação', 'Secretário(a) Escolar', 'Diretor(a)'])}`
        };
    }

    // ===== HISTÓRICO ESCOLAR =====
    async function historico(alunoId) {
        const [r, e] = await Promise.all([api(`/alunos/${alunoId}/historico`), escola()]);
        const a = r.aluno;
        const anos = r.anos || [];
        const disciplinas = [...new Set(anos.flatMap(h => (h.disciplinas || []).map(d => d.disciplina)))].sort((x, y) => x.localeCompare(y, 'pt-BR'));
        const notaDe = (h, nome) => {
            const d = (h.disciplinas || []).find(x => x.disciplina === nome);
            if (!d) return '–';
            return d.media_final === null && h.origem === 'andamento' ? `${nota(mediaParcial({ disciplinas: [d] }))}*` : nota(d.media_final);
        };
        const cab = anos.map(h => `<th>${h.ano}<span class="doc-det">${esc(h.serie_nome)}</span></th>`).join('');
        const matriz = disciplinas.map(nome => `<tr><td>${esc(nome)}</td>${anos.map(h => `<td>${notaDe(h, nome)}</td>`).join('')}</tr>`).join('');
        const resumo = anos.map(h => `
            <tr><td>${h.ano}</td><td>${esc(h.serie_nome)}</td><td>${esc(h.escola || e.nome)}</td><td>${esc(h.cidade_uf || '')}</td>
                <td>${h.dias_letivos ?? '–'}</td><td>${h.faltas ?? '–'}</td><td>${pct(h.frequencia_percentual)}</td>
                <td>${h.media_geral === null && h.origem === 'andamento' ? `${nota(mediaParcial(h))}*` : nota(h.media_geral)}</td><td>${resultado(h.resultado)}</td></tr>`).join('');
        const obs = anos.filter(h => h.observacao).map(h => `<li><strong>${h.ano}:</strong> ${esc(h.observacao)}</li>`).join('');

        return {
            html: `
            ${cabecalho(e, 'Histórico Escolar')}
            <section class="doc-secao">
                <h3>Identificação</h3>
                <div class="doc-dados">
                    ${campo('Aluno(a)', `<strong>${esc(a.nome)}</strong>`)}
                    ${campo('Matrícula', esc(a.matricula))}
                    ${campo('Data de nascimento', data(a.data_nascimento))}
                    ${campo('CPF', esc(a.cpf))}
                    ${campo('Filiação / responsáveis', filiacao(r.responsaveis) !== '–' ? filiacao(r.responsaveis) : esc(a.responsavel))}
                </div>
            </section>
            <section class="doc-secao">
                <h3>Vida escolar</h3>
                <div class="doc-rolagem"><table class="doc-tabela">
                    <thead><tr><th>Ano</th><th>Série/Ano</th><th>Escola</th><th>Cidade/UF</th><th>Dias letivos</th><th>Faltas</th><th>Frequência</th><th>Média</th><th>Resultado</th></tr></thead>
                    <tbody>${resumo || '<tr><td colspan="9">Nenhum ano registrado.</td></tr>'}</tbody>
                </table></div>
            </section>
            ${disciplinas.length ? `<section class="doc-secao">
                <h3>Médias finais por disciplina</h3>
                <div class="doc-rolagem"><table class="doc-tabela">
                    <thead><tr><th>Disciplina</th>${cab}</tr></thead><tbody>${matriz}</tbody>
                </table></div>
                ${anos.some(h => h.origem === 'andamento') ? '<p style="font-size:.8em;color:#666;margin:4px 0 0">* Ano em andamento: média parcial com as notas lançadas até agora.</p>' : ''}
            </section>` : ''}
            ${obs ? `<section class="doc-secao"><h3>Observações</h3><ul class="doc-lista">${obs}</ul></section>` : ''}
            ${rodape(e)}`
        };
    }

    // ===== BOLETIM =====
    async function boletim(alunoId, ano) {
        const [r, e] = await Promise.all([api(`/alunos/${alunoId}/historico`), escola()]);
        const anos = r.anos || [];
        if (!anos.length) throw new Error('Nenhum boletim encontrado para este aluno.');
        const b = anos.find(h => h.ano === Number(ano)) || anos[anos.length - 1];
        const a = r.aluno;
        const linhas = (b.disciplinas || []).map(d => {
            const parcial = [d.b1, d.b2, d.b3, d.b4].filter(v => v !== null && v !== undefined);
            const m = d.media_final ?? (parcial.length ? parcial.reduce((s, v) => s + v, 0) / parcial.length : null);
            return `<tr><td>${esc(d.disciplina)}</td>${['b1', 'b2', 'b3', 'b4'].map(k => `<td class="${classeNota(d[k], 6)}">${nota(d[k])}</td>`).join('')}
                <td class="${classeNota(m, 6)}"><strong>${nota(m)}</strong></td></tr>`;
        }).join('') || '<tr><td colspan="6">Nenhuma nota lançada.</td></tr>';
        return {
            anos: anos.map(h => h.ano), ano: b.ano,
            html: `
            ${cabecalho(e, 'Boletim Escolar', `Ano letivo ${b.ano}`)}
            <section class="doc-secao"><div class="doc-dados">
                ${campo('Aluno(a)', `<strong>${esc(a.nome)}</strong>`)}
                ${campo('Matrícula', esc(a.matricula))}
                ${campo('Turma / série', esc(b.serie_nome))}
            </div></section>
            <section class="doc-secao">
                <h3>Notas</h3>
                <div class="doc-rolagem"><table class="doc-tabela">
                    <thead><tr><th>Disciplina</th><th>1º Bim</th><th>2º Bim</th><th>3º Bim</th><th>4º Bim</th><th>Média</th></tr></thead>
                    <tbody>${linhas}</tbody>
                </table></div>
            </section>
            <section class="doc-secao"><div class="doc-resultado">
                <div><span>Média geral</span><strong>${nota(b.media_geral)}</strong></div>
                <div><span>Faltas</span><strong>${b.faltas ?? '–'}</strong></div>
                <div><span>Frequência</span><strong>${pct(b.frequencia_percentual)}</strong></div>
                <div><span>Resultado</span><strong>${resultado(b.resultado)}</strong></div>
            </div></section>
            ${rodape(e, ['Professor(a) / Coordenação', 'Responsável pelo aluno'])}`
        };
    }

    // ===== DECLARAÇÕES =====
    async function declaracao(alunoId, modelo) {
        const [a, r, e] = await Promise.all([api(`/alunos/${alunoId}`), api(`/alunos/${alunoId}/historico`), escola()]);
        const anos = r.anos || [];
        const atual = anos.find(h => h.origem === 'andamento') || anos[anos.length - 1] || {};
        const turma = atual.serie_nome || a.serie_nome || '________';
        const anoLetivo = atual.ano || new Date().getFullYear();
        const nasc = a.data_nascimento ? `, nascido(a) em <strong>${data(a.data_nascimento)}</strong>` : '';
        const resp = filiacao(r.responsaveis);
        const filho = resp !== '–' ? `, tendo como responsável(is) ${resp}` : '';
        const nome = `<strong>${esc(a.nome)}</strong>`;
        let titulo = 'Declaração de Matrícula';
        let texto = `Declaramos, para os devidos fins, que ${nome}${nasc}${filho}, matrícula nº <strong>${esc(a.matricula)}</strong>, está regularmente matriculado(a) nesta instituição de ensino, cursando o(a) <strong>${esc(turma)}</strong> no ano letivo de <strong>${anoLetivo}</strong>.`;
        if (modelo === 'frequencia') {
            titulo = 'Declaração de Frequência';
            texto = `Declaramos, para os devidos fins, que ${nome}${nasc}, matrícula nº <strong>${esc(a.matricula)}</strong>, aluno(a) do(a) <strong>${esc(turma)}</strong> no ano letivo de <strong>${anoLetivo}</strong>, frequenta regularmente as aulas desta instituição, com frequência de <strong>${pct(atual.frequencia_percentual)}</strong> até a presente data (${atual.faltas ?? 0} falta(s) em ${atual.dias_letivos ?? 0} dia(s) letivo(s) registrados).`;
        } else if (modelo === 'conclusao') {
            const concluido = [...anos].reverse().find(h => h.resultado === 'aprovado');
            if (!concluido) throw new Error('Este aluno ainda não tem ano letivo concluído com aprovação.');
            titulo = 'Declaração de Conclusão';
            texto = `Declaramos, para os devidos fins, que ${nome}${nasc}, matrícula nº <strong>${esc(a.matricula)}</strong>, concluiu com aprovação o(a) <strong>${esc(concluido.serie_nome)}</strong> no ano letivo de <strong>${concluido.ano}</strong> nesta instituição de ensino${concluido.media_geral !== null && concluido.media_geral !== undefined ? `, com média geral <strong>${nota(concluido.media_geral)}</strong>` : ''}.`;
        } else if (modelo === 'comportamento') {
            titulo = 'Declaração de Bom Comportamento';
            texto = `Declaramos, para os devidos fins, que ${nome}${nasc}, matrícula nº <strong>${esc(a.matricula)}</strong>, aluno(a) do(a) <strong>${esc(turma)}</strong> no ano letivo de <strong>${anoLetivo}</strong>, mantém bom comportamento e bom relacionamento com colegas, professores e funcionários desta instituição, nada constando em seus registros que o(a) desabone.`;
        }
        return {
            html: `
            ${cabecalho(e, titulo)}
            <p class="doc-texto">${texto}</p>
            <p class="doc-texto">Por ser verdade, firmamos a presente declaração.</p>
            ${rodape(e)}`
        };
    }

    const GERADORES = { ficha, historico, boletim, declaracao };
    const TITULOS = { ficha: 'Ficha Individual', historico: 'Histórico Escolar', boletim: 'Boletim', declaracao: 'Declaração' };

    // ===== página documento.html =====
    async function iniciarPagina() {
        const params = new URLSearchParams(window.location.search);
        const tipo = params.get('tipo') || 'ficha';
        const alunoId = parseInt(params.get('aluno'), 10);
        const folha = document.getElementById('doc-folha');
        const seletorAno = document.getElementById('doc-ano');
        document.getElementById('doc-barra-titulo').textContent = TITULOS[tipo] || 'Documento';

        if (!localStorage.getItem('access_token')) {
            window.location.href = 'login.html';
            return;
        }
        if (!GERADORES[tipo] || !alunoId) {
            folha.innerHTML = '<p class="doc-mensagem erro">Documento ou aluno não informado.</p>';
            return;
        }

        async function desenhar(ano) {
            folha.innerHTML = '<p class="doc-mensagem">Carregando…</p>';
            try {
                const doc = await GERADORES[tipo](alunoId, tipo === 'declaracao' ? params.get('modelo') : ano);
                folha.innerHTML = doc.html;
                document.title = `${TITULOS[tipo]} – ${folha.querySelector('.doc-dados strong, .doc-texto strong')?.textContent || ''}`;
                if (doc.anos && doc.anos.length > 1) {
                    seletorAno.innerHTML = doc.anos.map(a => `<option value="${a}" ${a === doc.ano ? 'selected' : ''}>Ano ${a}</option>`).join('');
                    seletorAno.hidden = false;
                }
            } catch (erro) {
                folha.innerHTML = `<p class="doc-mensagem erro">${esc(erro.message)}</p>`;
            }
        }

        seletorAno.addEventListener('change', () => {
            params.set('ano', seletorAno.value);
            history.replaceState(null, '', `?${params}`);
            desenhar(seletorAno.value);
        });
        document.getElementById('doc-imprimir').addEventListener('click', () => window.print());
        document.getElementById('doc-voltar').addEventListener('click', ev => {
            ev.preventDefault();
            if (history.length > 1) history.back(); else window.close();
        });
        await desenhar(params.get('ano'));
    }

    // Abre o documento numa nova aba (funciona igual no celular, tablet e computador)
    function abrir(tipo, alunoId, extras = {}) {
        if (!alunoId) { alert('Selecione um aluno.'); return; }
        const params = new URLSearchParams({ tipo, aluno: alunoId, ...extras });
        window.open(`documento.html?${params}`, '_blank', 'noopener');
    }

    return { iniciarPagina, abrir, ficha, historico, boletim, declaracao };
})();

// Na página documento.html o documento é montado sozinho (sem script inline, compatível com CSP)
if (document.body && document.body.classList.contains('pagina-documento')) {
    Documentos.iniciarPagina();
}
