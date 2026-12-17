import os
import uvicorn

# An empty host listens on every available interface
uvicorn.run("main:app", host="", port=int(os.getenv("PORT", "8000")))
