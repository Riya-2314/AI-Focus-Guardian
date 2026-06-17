# AI Focus Guardian

AI Focus Guardian is an AI-powered Chrome Extension designed to improve productivity by detecting and blocking distracting websites while providing analytics and focus insights.

## Features

- AI-powered website classification
- Automatic distraction blocking
- Custom whitelist management
- Productivity analytics dashboard
- User authentication system
- MongoDB Atlas integration
- FastAPI backend

## Tech Stack

### Frontend
- HTML
- CSS
- JavaScript
- Chrome Extension (Manifest V3)

### Backend
- FastAPI
- Python

### Database
- MongoDB Atlas

### AI
- Groq API

## Installation

```bash
pip install -r backend/requirements.txt
cd backend
uvicorn server:app --reload
```

## Environment Variables

Create a `.env` file:

```env
GROQ_API_KEY=your_api_key
MONGO_URI=your_mongodb_uri
```

## Author

Riya Singh
