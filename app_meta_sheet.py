import os
import logging
import json
from datetime import datetime
from flask import Flask, request, Response
from twilio.twiml.messaging_response import MessagingResponse
import openai
import gspread
from google.oauth2.service_account import Credentials

# ==============================================================================
# CONFIGURAÇÕES
# ==============================================================================

# ID da Planilha Google (Coloque o ID da sua planilha aqui ou nas variáveis do Render)
SHEET_ID = "1UfAxtLmB5LKNGoIOhue5jruSOA-AyC3CCQK6-P5YGvc"

# Caminho das credenciais (Render ou Local)
if os.path.exists("/etc/secrets/google-creds.json"):
    GOOGLE_SA_JSON_PATH = "/etc/secrets/google-creds.json"
else:
    GOOGLE_SA_JSON_PATH = "google-creds.json"

# Chave da OpenAI (Pega das variáveis de ambiente do Render)
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")
openai.api_key = OPENAI_API_KEY

app = Flask(__name__)

# Configuração de Log
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("bot_twilio")

# ==============================================================================
# FUNÇÕES AUXILIARES
# ==============================================================================


def normalize_text(text):
    """Padroniza texto para salvar na planilha."""
    try:
        import unicodedata
        return unicodedata.normalize('NFKD', text).encode('ASCII', 'ignore').decode('ASCII').title()
    except:
        return str(text)


def get_gspread_client():
    """Conecta na planilha."""
    try:
        scopes = ["https://www.googleapis.com/auth/spreadsheets",
                  "https://www.googleapis.com/auth/drive"]
        creds = Credentials.from_service_account_file(
            GOOGLE_SA_JSON_PATH, scopes=scopes)
        return gspread.authorize(creds)
    except Exception as e:
        logger.error(f"Erro Google Auth: {e}")
        return None


def parse_expense_openai(text):
    """Usa IA para entender a mensagem."""
    try:
        prompt = f"""
        Analise: "{text}".
        Retorne JSON com: amount (float), category (string), note (string), payment (string), type (expense ou income).
        Exemplo: {{"amount": 20.0, "category": "Transporte", "note": "Uber", "payment": "Pix", "type": "expense"}}
        """
        resp = openai.ChatCompletion.create(
            model="gpt-3.5-turbo", messages=[{"role": "user", "content": prompt}], temperature=0, max_tokens=150
        )
        content = resp.choices[0].message.content.strip()
        # Extrai o JSON da resposta
        s = content.find('{')
        e = content.rfind('}') + 1
        if s != -1 and e > s:
            data = json.loads(content[s:e])
            return (
                float(data.get("amount", 0.0)),
                normalize_text(data.get("category", "Geral")),
                str(data.get("note", text)),
                normalize_text(data.get("payment", "Outros")),
                str(data.get("type", "expense"))
            )
        return 0.0, "Geral", text, "Outros", "expense"
    except Exception as e:
        logger.error(f"Erro OpenAI: {e}")
        return 0.0, "Geral", text, "Outros", "expense"

# ==============================================================================
# WEBHOOK TWILIO (A Mágica Acontece Aqui)
# ==============================================================================


@app.route("/webhook", methods=["POST"])
def webhook():
    """Recebe mensagem do WhatsApp via Twilio."""
    try:
        # 1. Pega os dados que o Twilio mandou
        incoming_msg = request.values.get('Body', '').strip()
        sender = request.values.get('From', '')

        logger.info(f"Mensagem de {sender}: {incoming_msg}")

        # 2. Passa pro Cérebro (OpenAI)
        amount, cat, note, pay, type_ = parse_expense_openai(incoming_msg)

        # 3. Salva na Planilha
        gc = get_gspread_client()
        if gc:
            sh = gc.open_by_key(SHEET_ID)
            try:
                ws = sh.worksheet("Extrato_Geral")
            except:
                ws = sh.get_worksheet(0)

            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            val_str = f"{-amount if type_ == 'expense' else amount:.2f}".replace(
                ".", ",")

            # Adiciona a linha
            ws.append_row([now, val_str, cat, note, pay, type_, incoming_msg])
            logger.info("Salvo na planilha!")

        # 4. Responde pro WhatsApp (Usando XML do Twilio)
        # Twilio gosta de receber um XML chamado TwiML como resposta
        resp = MessagingResponse()
        msg = resp.message()

        if amount > 0:
            msg.body(f"✅ Salvo!\nR$ {amount:.2f} ({cat})")
        else:
            msg.body("🤖 Não entendi o valor. Tente 'Gastei 10 padaria'.")

        return str(resp)

    except Exception as e:
        logger.error(f"Erro Crítico: {e}")
        resp = MessagingResponse()
        resp.message("❌ Erro no sistema.")
        return str(resp)

# Rota simples para testar se o site está no ar


@app.route("/", methods=["GET"])
def home():
    return "Bot Twilio Ativo 🚀", 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
