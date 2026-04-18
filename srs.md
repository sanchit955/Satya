# 📄 Software Requirements Specification (SRS)

## SATYA — Real-Time Misinformation Detection System

---

## 1. Introduction

### 1.1 Purpose

SATYA is an AI-powered system designed to detect and counter misinformation in real time. It analyzes user-submitted content (WhatsApp forwards, news text, etc.) and provides a credibility score along with explanations and counter-messages.

### 1.2 Scope

The system enables:

* Detection of fake or misleading information
* Real-time fact-checking using AI and web sources
* Generation of user-friendly explanations
* WhatsApp-based automated responses

---

## 2. Overall Description

### 2.1 Product Perspective

SATYA is a hybrid system combining:

* Rule-based detection
* AI reasoning (LLM)
* Real-time web verification (Serper API)

### 2.2 Product Functions

* Accept text input from users
* Analyze content for misinformation
* Fetch real-time sources
* Generate truth score (0–100)
* Provide explanation and counter-message
* Deliver output via UI or WhatsApp bot

### 2.3 User Classes

* General Users (WhatsApp / Web users)
* Administrators (optional future feature)
* Developers (system maintenance)

---

## 3. System Features

### 3.1 Input Processing

* Accepts text input (English/Hindi)
* Handles short and long messages
* Detects factual vs non-factual content

### 3.2 Rule-Based Analysis

* Detects urgency phrases
* Identifies fear-based language
* Flags missing sources
* Detects manipulation patterns

### 3.3 Source Verification (Serper API)

* Fetches top 5 search results
* Extracts titles, links, snippets
* Classifies sources as:

  * Supported
  * Contradicted
  * Unverified

### 3.4 AI Reasoning (LLM)

* Evaluates factual accuracy
* Generates explanation
* Identifies key issues
* Suggests counter-message

### 3.5 Truth Score Calculation

* Rule Score (60%)
* AI Score (30%)
* Source Score (10%)
* Includes override logic for strong AI signals

### 3.6 Output Generation

* Truth Score (0–100)
* Verdict (Real / Fake / Uncertain)
* Explanation
* Key Issues
* Counter Message

---

## 4. External Interface Requirements

### 4.1 User Interface

* Web dashboard (HTML + Tailwind CSS)
* WhatsApp Bot interface

### 4.2 API Interface

* Endpoint: POST /analyze
* Input:
  {
  "text": "user input"
  }
* Output:
  {
  "score": int,
  "verdict": string,
  "explanation": string,
  "issues": string,
  "counter": string
  }

---

## 5. Non-Functional Requirements

### 5.1 Performance

* Response time < 3 seconds (average)
* Real-time analysis capability

### 5.2 Scalability

* Supports cloud deployment (Render)
* Can integrate external APIs (OpenAI, Serper)

### 5.3 Reliability

* Fallback to rule-based system if AI fails
* Graceful error handling

### 5.4 Security

* API key protection (environment variables)
* No sensitive data storage

### 5.5 Usability

* Simple UI
* WhatsApp-friendly responses
* Easy-to-understand explanations

---

## 6. System Architecture

The system consists of:

* Frontend (Web + WhatsApp Bot)
* Backend (FastAPI)
* Rule Engine
* Serper API (Search Layer)
* OpenAI LLM (Reasoning Layer)
* Score Engine
* Response Generator

---

## 7. Constraints

* Free-tier API limits (Serper/OpenAI)
* Dependency on external APIs
* Limited regional language support (future scope)

---

## 8. Assumptions

* Users provide text input only
* Internet connection available for API calls
* External APIs are operational

---

## 9. Future Enhancements

* Support for regional languages (Tamil, Bengali, etc.)
* Browser extension
* Image/video misinformation detection
* Community reporting dashboard
* NGO / fact-checker integrations

---

## 10. Conclusion

SATYA provides a scalable, explainable, and real-time solution to combat misinformation by combining AI, rule-based detection, and real-world verification.

---
