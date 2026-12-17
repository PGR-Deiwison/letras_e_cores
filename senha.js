// Troca de senha pelo próprio usuário (todos os perfis). Usa POST /api/alterar-senha.
// Basta incluir este arquivo e chamar abrirTrocaSenha() a partir de um botão.
(function () {
    const MINIMO = { aluno: 6 };

    function criarModal() {
        const fundo = document.createElement('div');
        fundo.id = 'troca-senha-fundo';
        fundo.setAttribute('role', 'dialog');
        fundo.setAttribute('aria-modal', 'true');
        fundo.setAttribute('aria-labelledby', 'troca-senha-titulo');
        fundo.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.5);display:flex;align-items:center;' +
            'justify-content:center;z-index:10000;padding:16px;';
        fundo.innerHTML = `
            <form id="troca-senha-form" style="background:#fff;border-radius:10px;padding:24px;width:100%;max-width:380px;
                box-shadow:0 10px 30px rgba(0,0,0,.25);font-family:inherit;">
                <h3 id="troca-senha-titulo" style="margin:0 0 16px;">🔑 Alterar senha</h3>
                <label style="display:block;margin-bottom:10px;">Senha atual
                    <input type="password" id="troca-senha-atual" autocomplete="current-password" required
                        style="width:100%;padding:10px;margin-top:4px;box-sizing:border-box;font-size:16px;">
                </label>
                <label style="display:block;margin-bottom:10px;">Nova senha
                    <input type="password" id="troca-senha-nova" autocomplete="new-password" required
                        style="width:100%;padding:10px;margin-top:4px;box-sizing:border-box;font-size:16px;">
                </label>
                <label style="display:block;margin-bottom:10px;">Repita a nova senha
                    <input type="password" id="troca-senha-confirma" autocomplete="new-password" required
                        style="width:100%;padding:10px;margin-top:4px;box-sizing:border-box;font-size:16px;">
                </label>
                <p id="troca-senha-msg" role="alert" style="min-height:1.2em;margin:8px 0;font-size:.9em;"></p>
                <div style="display:flex;gap:8px;justify-content:flex-end;flex-wrap:wrap;">
                    <button type="button" id="troca-senha-cancelar"
                        style="padding:10px 16px;border:1px solid #ccc;background:#f5f5f5;border-radius:6px;cursor:pointer;">Cancelar</button>
                    <button type="submit"
                        style="padding:10px 16px;border:0;background:#2c7be5;color:#fff;border-radius:6px;cursor:pointer;">Salvar</button>
                </div>
            </form>`;
        document.body.appendChild(fundo);
        const fechar = () => fundo.remove();
        fundo.addEventListener('click', e => { if (e.target === fundo) fechar(); });
        document.getElementById('troca-senha-cancelar').addEventListener('click', fechar);
        document.addEventListener('keydown', function esc(e) {
            if (e.key === 'Escape') { fechar(); document.removeEventListener('keydown', esc); }
        });
        document.getElementById('troca-senha-form').addEventListener('submit', enviar);
        if (window.adicionarOlhoSenha) {
            ['troca-senha-atual', 'troca-senha-nova', 'troca-senha-confirma']
                .forEach(id => window.adicionarOlhoSenha(document.getElementById(id)));
        }
        document.getElementById('troca-senha-atual').focus();
    }

    function mensagem(texto, ok) {
        const p = document.getElementById('troca-senha-msg');
        p.textContent = texto;
        p.style.color = ok ? '#1e7e34' : '#c82333';
    }

    async function enviar(evento) {
        evento.preventDefault();
        const atual = document.getElementById('troca-senha-atual').value;
        const nova = document.getElementById('troca-senha-nova').value;
        const confirma = document.getElementById('troca-senha-confirma').value;
        let tipo = '';
        try { tipo = (JSON.parse(localStorage.getItem('user_data') || '{}').tipo) || ''; } catch (e) { /* ignora */ }
        const minimo = MINIMO[tipo] || 8;
        if (nova.length < minimo) return mensagem(`A nova senha deve ter pelo menos ${minimo} caracteres.`);
        if (nova !== confirma) return mensagem('As duas senhas novas não são iguais.');
        if (nova === atual) return mensagem('A nova senha deve ser diferente da atual.');
        try {
            const resposta = await fetch(window.location.origin + '/api/alterar-senha', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json',
                           'Authorization': 'Bearer ' + (localStorage.getItem('access_token') || '') },
                body: JSON.stringify({ senha_atual: atual, nova_senha: nova })
            });
            const corpo = await resposta.json().catch(() => ({}));
            if (!resposta.ok) return mensagem(corpo.erro || 'Não foi possível alterar a senha.');
            mensagem('Senha alterada com sucesso.', true);
            setTimeout(() => { const f = document.getElementById('troca-senha-fundo'); if (f) f.remove(); }, 1200);
        } catch (e) {
            mensagem('Sem conexão com o servidor. Tente novamente.');
        }
    }

    window.abrirTrocaSenha = function () {
        if (!document.getElementById('troca-senha-fundo')) criarModal();
    };
})();
