import os
import json
import logging
import asyncio
from datetime import datetime
from dotenv import load_dotenv
from telegram import Update, InputFile
from telegram.ext import (Application, CommandHandler, MessageHandler,
                          ContextTypes, filters, ConversationHandler)
from transformers import pipeline
import qrcode

# Load environment variables (bot token stored in .env)
load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")

# Configure logging
logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
                    level=logging.INFO)
logger = logging.getLogger(__name__)

# Define file paths for data storage
CLIENT_DATA_FILE = "client_data.json"
REMINDER_DATA_FILE = "reminders.json"
UPLOAD_FOLDER = "uploads"

# Create upload folder if it doesn't exist
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# Load or initialize client data and reminders
if os.path.exists(CLIENT_DATA_FILE):
    with open(CLIENT_DATA_FILE, 'r') as f:
        client_data = json.load(f)
else:
    client_data = {}

if os.path.exists(REMINDER_DATA_FILE):
    with open(REMINDER_DATA_FILE, 'r') as f:
        reminders = json.load(f)
else:
    reminders = {}

# Load a tiny, Microsoft Model
generator = pipeline("text-generation", model="microsoft/phi-1_5")

# --- Command Handlers ---

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("👋 Welcome! I am your CA Office Bot.\nSend /help to see what I can do.")

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Here are some things I can do:\n"
        "/intake - Collect client details\n"
        "/upload - Upload a document\n"
        "/remind - Set a task reminder\n"
        "/payqr - Generate a UPI payment QR code\n"
        "/ask - Ask a legal/tax question (AI reply)"
    )

# --- Client Intake ---

async def intake(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Please enter your name:")
    return 1

async def intake_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['name'] = update.message.text
    await update.message.reply_text("Enter your contact number:")
    return 2

async def intake_contact(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['contact'] = update.message.text
    context.user_data['timestamp'] = datetime.now().isoformat()
    user_id = str(update.effective_user.id)
    client_data[user_id] = context.user_data
    with open(CLIENT_DATA_FILE, 'w') as f:
        json.dump(client_data, f, indent=2)
    await update.message.reply_text("✅ Client data saved.")
    return ConversationHandler.END

# --- Document Upload ---

async def upload(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Please upload a file.")
    return 1

async def handle_upload(update: Update, context: ContextTypes.DEFAULT_TYPE):
    file = update.message.document or update.message.photo[-1]  # photo fallback
    if not file:
        await update.message.reply_text("No file received. Try again.")
        return ConversationHandler.END

    filename = f"{update.effective_user.id}_{file.file_unique_id}_{file.file_name}"
    file_path = os.path.join(UPLOAD_FOLDER, filename)
    await file.get_file().download_to_drive(file_path)
    await update.message.reply_text(f"✅ File saved as {filename}")
    return ConversationHandler.END

# --- Task Reminder ---

async def remind(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("What is the task?")
    return 1

async def set_task(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['task'] = update.message.text
    await update.message.reply_text("When is it due? (e.g. 2025-08-10)")
    return 2

async def set_due(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['due'] = update.message.text
    reminders[str(update.effective_user.id)] = context.user_data
    with open(REMINDER_DATA_FILE, 'w') as f:
        json.dump(reminders, f, indent=2)
    await update.message.reply_text("✅ Reminder saved.")
    return ConversationHandler.END

# --- Payment QR Code ---

async def payqr(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Enter UPI ID to generate QR:")
    return 1

async def generate_qr(update: Update, context: ContextTypes.DEFAULT_TYPE):
    upi_id = update.message.text.strip()
    upi_uri = f"upi://pay?pa={upi_id}&pn=CA%20Office&cu=INR"
    qr_img = qrcode.make(upi_uri)
    qr_file_path = os.path.join(UPLOAD_FOLDER, f"qr_{update.effective_user.id}.png")
    qr_img.save(qr_file_path)
    await update.message.reply_photo(photo=InputFile(qr_file_path), caption=f"💳 Scan to pay {upi_id}")
    return ConversationHandler.END

# --- GPT-style Query ---

async def ask(update: Update, context: ContextTypes.DEFAULT_TYPE):
    prompt = update.message.text.replace("/ask", "").strip()
    if not prompt:
        await update.message.reply_text("Please enter your question after /ask")
        return
    response = generator(prompt, max_new_tokens=100)[0]['generated_text']
    await update.message.reply_text(response.strip())

# --- Main Application Setup ---

async def main():
    app = Application.builder().token(BOT_TOKEN).build()

    # Client intake
    intake_conv = ConversationHandler(
        entry_points=[CommandHandler("intake", intake)],
        states={
            1: [MessageHandler(filters.TEXT & ~filters.COMMAND, intake_name)],
            2: [MessageHandler(filters.TEXT & ~filters.COMMAND, intake_contact)]
        },
        fallbacks=[]
    )

    # File upload
    upload_conv = ConversationHandler(
        entry_points=[CommandHandler("upload", upload)],
        states={1: [MessageHandler(filters.Document.ALL | filters.PHOTO, handle_upload)]},
        fallbacks=[]
    )

    # Reminder
    reminder_conv = ConversationHandler(
        entry_points=[CommandHandler("remind", remind)],
        states={
            1: [MessageHandler(filters.TEXT & ~filters.COMMAND, set_task)],
            2: [MessageHandler(filters.TEXT & ~filters.COMMAND, set_due)]
        },
        fallbacks=[]
    )

    # QR Code
    qr_conv = ConversationHandler(
        entry_points=[CommandHandler("payqr", payqr)],
        states={1: [MessageHandler(filters.TEXT & ~filters.COMMAND, generate_qr)]},
        fallbacks=[]
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("ask", ask))
    app.add_handler(intake_conv)
    app.add_handler(upload_conv)
    app.add_handler(reminder_conv)
    app.add_handler(qr_conv)

    # ✅ Keeps app alive inside Hugging Face Spaces
    await app.initialize()
    await app.start()
    await app.updater.start_polling()
    await app.updater.idle()
    
if __name__ == '__main__':
    asyncio.run(main())