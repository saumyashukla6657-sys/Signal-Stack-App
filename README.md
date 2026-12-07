# Signal Stack - Executive Intelligence Engine

## Local Setup
1. git clone https://github.com/saumyashukla6657-sys/Signal-Stack-App.git && cd Signal-Stack-App
2. python -m venv venv and activate venv
3. pip install -r requirements.txt
4. Set GEMINI_API_KEY in .env
5. streamlit run app.py

## Docker
docker build -t signal-stack . && docker run -p 8501:8501 -e GEMINI_API_KEY=your_key signal-stack
