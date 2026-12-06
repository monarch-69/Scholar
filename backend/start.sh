echo "Intiating the local python interpreter..."
source ./.venv/bin/activate
echo "Spinning up the `uvicorn` server"
uvicorn app:app --reload 
