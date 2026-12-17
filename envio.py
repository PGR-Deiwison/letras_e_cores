"""Envio do código de recuperação de senha por email (SMTP) ou SMS (Twilio).

Só usa a biblioteca padrão do Python. Cada canal fica disponível apenas quando suas
variáveis de ambiente estão preenchidas (ver config.py e .env.example).
"""

import base64
import json
import re
import smtplib
import ssl
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage

import config


class ErroEnvio(Exception):
    """O provedor de email/SMS recusou ou não respondeu."""


def email_disponivel() -> bool:
    return bool(config.SMTP_HOST and config.SMTP_REMETENTE)


def sms_disponivel() -> bool:
    return bool(config.TWILIO_ACCOUNT_SID and config.TWILIO_AUTH_TOKEN and config.TWILIO_NUMERO)


def canais_disponiveis() -> dict:
    return {'email': email_disponivel(), 'celular': sms_disponivel()}


def celular_e164(numero: str) -> str:
    """Converte '(82) 99385-8882' em '+5582993858882'. Retorna '' se não parecer um celular."""
    numero = (numero or '').strip()
    digitos = re.sub(r'\D', '', numero)
    if numero.startswith('+'):
        return '+' + digitos if 10 <= len(digitos) <= 15 else ''
    if digitos.startswith('0'):
        digitos = digitos.lstrip('0')
    if len(digitos) in (10, 11):            # DDD + número, sem o código do país
        return '+55' + digitos
    if len(digitos) in (12, 13) and digitos.startswith('55'):
        return '+' + digitos
    return ''


def mascarar_email(email: str) -> str:
    usuario, _, dominio = (email or '').partition('@')
    if not dominio:
        return ''
    return (usuario[:2] + '***@' + dominio) if len(usuario) > 2 else (usuario[:1] + '***@' + dominio)


def mascarar_celular(numero: str) -> str:
    digitos = re.sub(r'\D', '', numero or '')
    return f'(**) *****-{digitos[-4:]}' if len(digitos) >= 4 else ''


def enviar_email(destino: str, assunto: str, texto: str) -> None:
    mensagem = EmailMessage()
    mensagem['Subject'] = assunto
    mensagem['From'] = config.SMTP_REMETENTE
    mensagem['To'] = destino
    mensagem.set_content(texto)
    contexto = ssl.create_default_context()
    try:
        if config.SMTP_PORTA == 465:
            servidor = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORTA, timeout=20, context=contexto)
        else:
            servidor = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORTA, timeout=20)
            servidor.ehlo()
            if servidor.has_extn('starttls'):
                servidor.starttls(context=contexto)
            elif config.SMTP_USUARIO:   # nunca manda a senha do email sem criptografia
                servidor.close()
                raise ErroEnvio('O servidor de email não oferece conexão segura (STARTTLS)')
        with servidor:
            if config.SMTP_USUARIO:
                servidor.login(config.SMTP_USUARIO, config.SMTP_SENHA)
            servidor.send_message(mensagem)
    except (smtplib.SMTPException, OSError) as e:
        raise ErroEnvio(f'Falha no envio do email: {e.__class__.__name__}') from e


def enviar_sms(numero: str, texto: str) -> None:
    destino = celular_e164(numero)
    if not destino:
        raise ErroEnvio('Celular cadastrado em formato inválido')
    url = f'https://api.twilio.com/2010-04-01/Accounts/{config.TWILIO_ACCOUNT_SID}/Messages.json'
    corpo = urllib.parse.urlencode({'To': destino, 'From': config.TWILIO_NUMERO, 'Body': texto}).encode()
    credencial = base64.b64encode(f'{config.TWILIO_ACCOUNT_SID}:{config.TWILIO_AUTH_TOKEN}'.encode()).decode()
    pedido = urllib.request.Request(url, data=corpo, method='POST',
                                    headers={'Authorization': f'Basic {credencial}'})
    try:
        with urllib.request.urlopen(pedido, timeout=20) as resposta:
            json.loads(resposta.read() or b'{}')
    except urllib.error.HTTPError as e:
        raise ErroEnvio(f'Twilio respondeu HTTP {e.code}') from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ErroEnvio(f'Falha no envio do SMS: {e.__class__.__name__}') from e
