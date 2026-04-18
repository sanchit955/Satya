# 🛡️ SATYA — Truth. In Real Time.

**Real-Time WhatsApp Misinformation Detector — Built for India, Powered by AI**

SATYA is an AI-powered system that detects misinformation in real-time from WhatsApp messages, news content, and social media posts — and provides a **Truth Score**, **AI explanation**, and a **ready-to-forward counter message**.

---

## 🚨 The Problem

* 🔥 Fake news spreads faster than truth on WhatsApp
* 😰 Causes panic, scams, and misinformation
* 🌐 Most tools ignore Hindi & regional languages
* ⏱️ No real-time detection system exists

---

## 💡 The Solution

SATYA analyzes incoming content instantly and provides:

* 📊 **Truth Score (0–100)**
* 🧠 **AI Explanation (why it's true/false)**
* ⚠️ **Key Issues detected (fear, urgency, etc.)**
* 📢 **WhatsApp-ready counter message**

---

## ⚙️ How It Works

```
User Input (WhatsApp / Text)
        ↓
Rule-Based Detection (patterns)
        ↓
AI Reasoning (Llama via Ollama)
        ↓
(Optional) Source Verification (Serper API)
        ↓
Truth Score + Explanation + Counter Message
```

---

## ✨ Features

* ⚡ Real-time analysis (under seconds)
* 🇮🇳 Hindi + English support
* 🧠 Hybrid AI + rule-based system
* ⚠️ Manipulation detection (fear, urgency, scams)
* 📱 WhatsApp bot integration
* 🔒 Privacy-first (runs locally with optional APIs)

---

## 🛠️ Tech Stack

* **Frontend:** HTML, Tailwind CSS
* **Backend:** FastAPI (Python)
* **AI Engine:** Ollama + Llama 3
* **Search API:** Serper (Google search API)
* **Automation:** Puppeteer (WhatsApp bot)

---

## 🚀 How to Run

### 1. Clone the repo

```bash
git clone https://github.com/your-username/SATYA.git
cd SATYA
```

---

### 2. Setup Backend

```bash
cd Backend
python3 -m venv venv
source venv/bin/activate   # Mac/Linux
pip install -r requirements.txt
```

---

### 3. Start Ollama

```bash
ollama serve
```

```bash
ollama run llama3
```

---

### 4. Setup Environment Variables

Create `.env` inside Backend:

```
SERPER_API_KEY=your_api_key_here
```

---

### 5. Run Backend

```bash
python main.py
```

---

### 6. Open Frontend

```
Frontend/Dashboard.html
```

---

### 7. Run WhatsApp Bot (Optional)

```bash
cd WhatsApp-Bot
npm install
npm start
```

Scan QR → bot starts auto-replying.

---

## 🧪 Example Inputs

| Input                           | Expected Output |
| ------------------------------- | --------------- |
| Modi is Prime Minister of India | ✅ Real          |
| NASA will shut down in 4 days   | ❌ Fake          |
| New bank rule from tomorrow     | ⚠️ Uncertain    |

---

## 📊 Truth Score Logic

SATYA uses a hybrid scoring system:

* **Rule Score (60%)** → detects patterns (fear, urgency, etc.)
* **AI Score (30%)** → semantic reasoning via LLM
* **Source Score (10%)** → verification via search results

👉 Final Score = weighted combination of all three

---

## 🔮 Future Scope

* 🌍 Regional languages (Tamil, Bengali, etc.)
* 🌐 Browser extension (Chrome, WhatsApp Web)
* 🖼️ Image & video verification
* 🤝 NGO & fact-checking partnerships

---

## 🏆 Impact

* 500M+ WhatsApp users in India
* Stops misinformation at source
* Empowers users to verify before forwarding

---

## 🤖 Demo Flow

1. User sends a WhatsApp message
2. Bot auto-detects
3. SATYA analyzes instantly
4. Returns truth score + explanation
5. User forwards the correction

---

## 🔒 Privacy

* Runs locally using Ollama
* No data stored or shared
* Optional APIs only for verification

---

## 👨‍💻 Built By

Sanchit Sharma
KIET Ghaziabad — CSIT

---

## 🚀 Final Note

**SATYA is not just a project — it’s a real-time misinformation defense system.**

Built for India. Designed for scale. Ready for the world. 🌍
