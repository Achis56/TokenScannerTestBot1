import requests
import asyncio
import re
from typing import Dict, Any, Tuple, List, Optional
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from telegram.constants import ParseMode
import os # Diperlukan jika nanti menggunakan Gemini API Key via Environment Variable


TELEGRAM_TOKEN = "" 

SOLSCAN_API_KEY = "" 

# --- PETA JARINGAN (MULTI-CHAIN) ---
CHAIN_MAP: Dict[str, Dict[str, Any]] = {
    "bsc": {
        "goplus_id": "56",
        "dexscreener_name": "bsc",
        "name": "BNB Chain (BSC)",
        "address_type": "EVM"
    },
    "solana": {
        "goplus_id": "1399811149",
        "dexscreener_name": "solana",
        "name": "Solana",
        "address_type": "SOL"
    }
}

# --- 2. LOGIKA UTAMA & FUNGSI API ---
# (Fungsi determine_chain, get_solscan_data, get_token_security, get_dexscreener_data, 
# get_trending_tokens, dan calculate_risk_score tetap sama)


# ...
def determine_chain(contract_address: str) -> Optional[Dict[str, Any]]:
    """Mendeteksi jaringan berdasarkan format alamat."""
    if re.match(r'^0x[a-fA-F0-9]{40}$', contract_address):
        return CHAIN_MAP['bsc'] 
    if re.match(r'^[1-9A-HJ-NP-Za-km-z]{32,44}$', contract_address):
        return CHAIN_MAP['solana']
    return None 

async def get_solscan_data(contract_address: str, api_key: str) -> Dict[str, Any]:
    """Mengambil Holders Count (Hanya sebagai placeholder untuk fitur Solscan)."""
    if not api_key:
        return {}
    return {} # Placeholder Data N/A

async def get_token_security(contract_address: str, chain_id_goplus: str) -> Dict[str, Any]:
    url = f"https://api.gopluslabs.io/api/v1/token_security/{chain_id_goplus}?contract_addresses={contract_address}"
    try:
        response = requests.get(url)
        response.raise_for_status()
        data = response.json()
        if data.get("result"):
            return data["result"].get(contract_address.lower())
        return None
    except requests.exceptions.RequestException as e:
        print(f"Error GoPlus API: {e}")
        return None

async def get_dexscreener_data(token_address: str, chain_name_dexscreener: str) -> Dict[str, Any]:
    url = f"https://api.dexscreener.com/latest/dex/tokens/{token_address}" 
    try:
        response = requests.get(url)
        response.raise_for_status()
        data = response.json()
        
        if data.get("pairs"):
            for pair in data["pairs"]:
                if pair["chainId"].lower() == chain_name_dexscreener.lower():
                    return pair 
        return None
    except requests.exceptions.RequestException as e:
        print(f"Error DexScreener API: {e}")
        return None

async def get_trending_tokens() -> Optional[List[Dict[str, Any]]]:
    """Mengambil daftar 5 token trending (volume tertinggi) dari DexScreener (fokus BSC & SOL)."""
    
    url = "https://api.dexscreener.com/latest/dex/search?q=BNB%20SOL"
    
    try:
        response = requests.get(url)
        response.raise_for_status()
        data = response.json()
        
        pairs = data.get('pairs', [])
        
        valid_chains = [CHAIN_MAP['bsc']['dexscreener_name'], CHAIN_MAP['solana']['dexscreener_name']]
        
        filtered_pairs = [
            p for p in pairs 
            if p['chainId'].lower() in valid_chains and p.get('volume', {}).get('h24')
        ]
        
        filtered_pairs.sort(key=lambda x: x.get('volume', {}).get('h24', 0), reverse=True)
        
        return filtered_pairs[:5]
        
    except requests.exceptions.RequestException as e:
        print(f"Error Trending API: {e}")
        return None

def calculate_risk_score(security_data: Dict[str, Any]) -> Tuple[int, List[str]]:
    risk_score = 0
    risk_description = []
    
    if not security_data:
        return (10, ["MUTLAK: Gagal mengambil data keamanan dari GoPlus."])

    is_honeypot = security_data.get('is_honeypot', '0')
    if is_honeypot == '1':
        risk_score += 10 
        risk_description.append("MUTLAK: Dideteksi sebagai Honeypot (Penjualan Gagal).")
        return (risk_score, risk_description) 

    sell_tax_rate = float(security_data.get('sell_tax', 0)) * 100
    if sell_tax_rate > 10.0:
        risk_score += 7 
        risk_description.append(f"TINGGI: Pajak Jual mencapai {sell_tax_rate:.2f}% (Bisa Rugi Saat Jual).")
    elif sell_tax_rate > 5.0:
        risk_score += 3
        risk_description.append(f"SEDANG: Pajak Jual mencapai {sell_tax_rate:.2f}%.")
        
    owner_address = security_data.get('owner_address', '')
    owner_renounced = owner_address == '' or owner_address == '0x0000000000000000000000000000000000000000'
    if not owner_renounced:
        risk_score += 5 
        risk_description.append("SEDANG: Kepemilikan kontrak belum dibuang (risiko perubahan aturan sewaktu-waktu).")

    if not risk_description:
        risk_description.append("Status Risiko Minimal. Tidak ada anomali terdeteksi.")

    return (risk_score, risk_description)

## --- START: FUNGSI BARU UNTUK MANUAL ANALYSIS  ---

def parse_security_data_manual(text_data: str) -> Dict[str, Any]:
    """Mengubah teks laporan keamanan mentah menjadi dictionary Python."""
    data = {'error': False}
    
    # --- PARSING DATA NUMERIK ---
    
    # Ekstraksi Market Cap (MC)
    mc_match = re.search(r"MC:\s+\$([\d\.]+)[KMB]", text_data, re.IGNORECASE)
    if mc_match:
        value_str = mc_match.group(1)
        suffix = mc_match.group(0)[-1].upper() # Ambil K, M, atau B
        value = float(value_str)
        if suffix == 'M':
            data['mc_usd'] = value * 1_000_000
        elif suffix == 'B':
            data['mc_usd'] = value * 1_000_000_000
        else: # K
            data['mc_usd'] = value * 1_000
    else:
        data['mc_usd'] = 0.0


    # Ekstraksi Likuiditas (Liq)
    liq_match = re.search(r"Liq:\s+\$([\d\.]+)[KMB]", text_data, re.IGNORECASE)
    if liq_match:
        value_str = liq_match.group(1)
        suffix = liq_match.group(0)[-1].upper()
        value = float(value_str)
        if suffix == 'M':
            data['liq_usd'] = value * 1_000_000
        elif suffix == 'B':
            data['liq_usd'] = value * 1_000_000_000
        else: # K
            data['liq_usd'] = value * 1_000
    else:
        data['liq_usd'] = 0.0

    # Ekstraksi Kepemilikan Top (Top Holder %)
    # Mencari pola: kata 'Top' diikuti oleh angka dan %
    top_holder_match = re.search(r"Top:\s*([\d]+)%", text_data, re.IGNORECASE)
    data['top_holder_perc'] = int(top_holder_match.group(1)) if top_holder_match else 100

    # Ekstraksi Usia (Age) - Contoh: Age: 7d
    age_match = re.search(r"Age:\s*([\d]+)d", text_data, re.IGNORECASE)
    data['age_days'] = int(age_match.group(1)) if age_match else 0

    # --- PARSING STATUS KONTRAK (BOOLEAN CHECK) ---
    
    
    # Mencari status Mint:
    mint_status_match = re.search(r'Mint:\s*([^\n|]*)', text_data, re.IGNORECASE)
    # Jika hasil match kosong atau hanya spasi, diasumsikan NONAKTIF, jika ada teks (misal: "Active") berarti AKTIF
    data['mint_enabled'] = bool(mint_status_match and mint_status_match.group(1).strip())

    # Mencari status Freeze:
    freeze_status_match = re.search(r'Freeze:\s*([^\n|]*)', text_data, re.IGNORECASE)
    data['freeze_enabled'] = bool(freeze_status_match and freeze_status_match.group(1).strip())

    return data

# --- END: FUNGSI BARU UNTUK MANUAL ANALYSIS (DIPERBAIKI) ---
def analyze_risk_with_rules(parsed_data: dict) -> Tuple[int, str]:
    """Menerapkan Rule-Based Filtering pada data yang sudah diparsing."""
    
    mc = parsed_data['mc_usd']
    liq = parsed_data['liq_usd']
    top_holder = parsed_data['top_holder_perc']
    age = parsed_data['age_days']
    
    risk_score = 0
    risks = []

    # --- ATURAN KEAMANAN (RULES) ---

    # A. Risiko Kontrak (Prioritas Tinggi)
    if parsed_data['mint_enabled']:
        risk_score += 10
        risks.append("❌ KRITIS: Fungsi 'Mint' Aktif (Risiko Supply Bertambah).")
    if parsed_data['freeze_enabled']:
        risk_score += 10
        risks.append("❌ KRITIS: Fungsi 'Freeze' Aktif (Token user bisa dibekukan).")

    # B. Risiko Likuiditas (Potensi Rug Pull/Slippage)
    if liq < 50000.00: # Di bawah $50K USD
        risk_score += 7
        risks.append(f"⚠️ WASPADA: Likuiditas Rendah (${liq:,.0f}). Potensi slippage tinggi/manipulasi.")

    # C. Risiko Konsentrasi Holder (Potensi Dumping)
    if top_holder >= 15: # Jika 1 top holder menguasai 15% atau lebih
        risk_score += 5
        risks.append(f"⚠️ WASPADA: Top Holder menguasai {top_holder}%. Risiko dumping tinggi.")

    # D. Risiko Usia (Token Baru)
    if age < 30: 
        risks.append(f"ℹ️ INFO: Token sangat baru ({age} hari). Volatilitas tinggi.")
        
    # --- KESIMPULAN AKHIR ---
    
    if not risks:
        return (0, "✅ AMAN: Tidak ada risiko kritis yang terdeteksi berdasarkan data yang diberikan.")
    
    # Format Laporan Akhir
    report_header = f"<b>🚨 LAPORAN MANUAL: RISIKO {risk_score}/10 DITANGANI</b>\n"
    report_details = "\n".join(risks)
    
    return (risk_score, report_header + report_details)

# --- END: FUNGSI BARU UNTUK MANUAL ANALYSIS ---


# --- 3. FUNGSI HANDLER DAN FORMATTING ---

# (Fungsi format_combined_report tetap sama)
def format_combined_report(security_data: Dict[str, Any], dexscreener_data: Dict[str, Any], contract_address: str, 
                         chain_config: Dict[str, Any], risk_score: int, risk_details: List[str], solscan_data: Dict[str, Any]) -> str:

    status_emoji = '✅' if risk_score <= 3 else ('⚠️' if risk_score <= 7 else '❌')
    status_label = 'AMAN' if risk_score <= 3 else ('WASPADA' if risk_score <= 7 else 'BERBAHAYA')
    
    if not security_data and risk_score == 10: 
        status_emoji = '⚠️'
        status_label = 'DATA INKOMPLET'
        risk_score = 'N/A' 

    pair_address = dexscreener_data.get('pairAddress', '') if dexscreener_data else ''
    mc = float(dexscreener_data.get('fdv', 0)) if dexscreener_data and dexscreener_data.get('fdv') else 0
    liquidity_usd = float(dexscreener_data.get('liquidity', {}).get('usd', 0)) if dexscreener_data and dexscreener_data.get('liquidity') else 0
    vol_24h = float(dexscreener_data.get('volume', {}).get('h24', 0)) if dexscreener_data and dexscreener_data.get('volume') else 0

    report_parts = [
        f"<b>{status_emoji} LAPORAN ANALISIS TOKEN ({chain_config['name']})</b>",
        f"<b>STATUS RISIKO BOT: {status_label}</b> ({risk_score}/10)\n",
        
        "<b>--- 📊 DETAIL FUNDAMENTAL ---</b>",
        f"┣ **MC:** ${mc:,.2f}", 
        f"┣ **Liq:** ${liquidity_usd:,.2f}",
        f"┗ **Vol 24h:** ${vol_24h:,.2f}",
        
        "\n<b>--- 🫂 KOMUNITAS & AKTIVITAS ---</b>",
    ]
        
    if chain_config['address_type'] == 'SOL' and solscan_data and solscan_data.get('total_holders'):
        report_parts.append(f"┣ **Holders Count:** {solscan_data.get('total_holders', 'N/A'):,}")
        report_parts.append(f"┗ **Top 1% Dom:** {solscan_data.get('top_holder_percent', 'N/A')}% (Solscan)")
    else:
        report_parts.append("┣ **Holders Count:** N/A (Membutuhkan API Premium/Spesialis)")
        report_parts.append("┗ **Top 1% Dom:** N/A (Membutuhkan Analisis Dompet Lanjut)")


    report_parts.append("\n<b>--- 🛡️ ANALISIS RISIKO BOT (GoPlus) ---</b>")
    report_parts.append("<b>Penyebab Skor:</b>")
        
    for detail in risk_details:
        report_parts.append(f" - {detail}")

    if security_data:
        buy_tax = float(security_data.get('buy_tax', 0)) * 100
        sell_tax = float(security_data.get('sell_tax', 0)) * 100
        report_parts.append(f"💰 Pajak Beli: {buy_tax:.2f}% | Pajak Jual: {sell_tax:.2f}%")
    
    if dexscreener_data:
        dexscreener_url_path = f"{chain_config['dexscreener_name']}/{pair_address}" if pair_address else f"token/{contract_address}"
        report_parts.append(f"\n🔗 <a href='https://dexscreener.com/{dexscreener_url_path}'>Lihat Pair di DexScreener</a>")

    report_parts.append(f"\nAlamat Kontrak: <code>{contract_address}</code>")
    report_parts.append("<i>Disclaimer: Analisis ini bukan nasihat keuangan. DYOR.</i>")
    
    return "\n".join(report_parts)


# --- HANDLER BARU: /manual_analysis ---
async def manual_analysis_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text(
            "❌ Format tidak benar. Kirim data yang ingin dianalisis setelah perintah:\n\n"
            "Contoh:\n"
            "<code>/manual_analysis\n"
            "Mint: | Freeze:\n"
            "Age: 7d • MC: $247K • Liq: $66.7K\n"
            "Top: 17%</code>"
            , parse_mode=ParseMode.HTML
        )
        return

    # Gabungkan semua argumen menjadi satu string (termasuk baris baru)
    raw_data = update.message.text.replace("/manual_analysis", "", 1).strip()
    
    if not raw_data:
        await update.message.reply_text("❌ Data yang dimasukkan kosong. Harap masukkan metrik token.")
        return

    await update.message.reply_text("🔎 Menganalisa data manual dengan aturan Bot...")
    
    try:
        parsed_data = parse_security_data_manual(raw_data)
        risk_score, final_report = analyze_risk_with_rules(parsed_data)

        # Tambahkan catatan bahwa ini adalah analisis manual
        final_report += "\n\n<i>Analisis ini didasarkan pada data yang Anda masukkan (Manual Rule-Based Analysis).</i>"
        
        await update.message.reply_text(final_report, parse_mode=ParseMode.HTML)
    
    except Exception as e:
        print(f"Error pada manual analysis: {e}")
        await update.message.reply_text("❌ Terjadi kesalahan saat memproses data. Pastikan format data Anda sudah benar.")


# --- HANDLER: /start ---
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    supported_chains = ", ".join(CHAIN_MAP[c]['name'] for c in CHAIN_MAP.keys())
    await update.message.reply_text(
        f"Halo! 👋 Saya adalah Bot Analisis Keamanan Token Multi-Chain.\n\n"
        f"1. Kirim **alamat kontrak EVM (0x...)** atau **Solana (Base58)** untuk analisis API Otomatis.\n"
        f"2. Gunakan **<code>/manual_analysis</code>** untuk menganalisis data tekstual yang Anda masukkan (Contoh: Laporan dari Tools Lain).\n"
        f"3. Gunakan /trending untuk melihat token yang sedang populer.\n\n"
        f"Jaringan yang didukung: <b>{supported_chains}</b>."
        , parse_mode=ParseMode.HTML
    )

# (Sisa handler lama /trending dan auto_detect_handler tetap sama)
# ...
async def trending_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("⏳ Mencari 5 token trending (volume tertinggi) di BNB Chain & Solana...")
    
    trending_pairs = await get_trending_tokens()
    
    if not trending_pairs:
        await update.message.reply_text("❌ Gagal mendapatkan data trending atau tidak ada token aktif yang ditemukan.")
        return

    # Format output
    report = ["<b>🔥 5 TOKEN TRENDING (VOLUME TERTINGGI) 🔥</b>\n"]
    
    for i, pair in enumerate(trending_pairs):
        # Ambil nama chain yang user-friendly
        chain_name = [c['name'] for c in CHAIN_MAP.values() if c['dexscreener_name'] == pair['chainId'].lower()][0]
        
        price = float(pair.get('priceUsd', 0))
        vol_24h = float(pair.get('volume', {}).get('h24', 0))
        liq = float(pair.get('liquidity', {}).get('usd', 0))
        
        report.append(f"<b>{i+1}. {pair['baseToken']['symbol']} ({chain_name})</b>")
        report.append(f"   Harga: ${price:,.5f} | Vol 24h: ${vol_24h:,.2f}")
        report.append(f"   Liq: ${liq:,.2f}\n")
        
    report.append("\n<i>Data disediakan oleh DexScreener.</i>")
    
    await update.message.reply_text("\n".join(report), parse_mode=ParseMode.HTML)


# --- HANDLER: AUTO DETECT TOKEN ---
async def auto_detect_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    contract_address = update.message.text.strip()
    
    chain_config = determine_chain(contract_address)
    
    if chain_config is None:
        # Pengecekan tambahan: pastikan bukan input dari manual analysis
        if contract_address.startswith("Mint:") or contract_address.startswith("Age:"):
             await update.message.reply_text("❌ Format alamat tidak dikenal. Jika Anda ingin menganalisis data mentah, gunakan perintah <code>/manual_analysis</code> diikuti data Anda.", parse_mode=ParseMode.HTML)
             return
             
        await update.message.reply_text("❌ Format alamat tidak dikenal. Hanya mendukung alamat EVM atau Solana.", parse_mode=ParseMode.HTML)
        return

    await update.message.reply_text(f"🔎 Menganalisa token di jaringan {chain_config['name']}...", parse_mode=ParseMode.HTML)

    # Panggilan API
    security_task = asyncio.create_task(get_token_security(contract_address, chain_config["goplus_id"]))
    dexscreener_task = asyncio.create_task(get_dexscreener_data(contract_address, chain_config["dexscreener_name"]))
    solscan_data = {}
    
    if chain_config["address_type"] == "SOL":
        solscan_task = asyncio.create_task(get_solscan_data(contract_address, SOLSCAN_API_KEY))
        solscan_data = await solscan_task
        
    security_data = await security_task
    dexscreener_data = await dexscreener_task
    
    # Proses Data
    risk_score, risk_details = calculate_risk_score(security_data)
    
    # Buat Laporan
    report = format_combined_report(security_data, dexscreener_data, contract_address, chain_config, risk_score, risk_details, solscan_data)
    
    await update.message.reply_text(report, parse_mode=ParseMode.HTML, disable_web_page_preview=True)


# --- 4. FUNGSI UTAMA (MAIN) ---
def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    
    # HANDLERS (Memperbaiki NameError dengan memastikan fungsi sudah didefinisikan di atas)
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("trending", trending_command)) 
    
    # HANDLER BARU
    app.add_handler(CommandHandler("manual_analysis", manual_analysis_command))
    
    # Handler utama untuk alamat kontrak (pastikan memfilter pesan yang bukan perintah)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, auto_detect_handler)) 
    
    return app

if __name__ == "__main__":
    print("Bot sedang berjalan...")
    application = main()
    application.run_polling(poll_interval=3)