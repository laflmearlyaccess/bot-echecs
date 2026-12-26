# Bot d'analyse d'échecs

Local : copier .env.example en .env, le remplir, puis `pip install -r requirements.txt` et `python bot.py`.

Serveur Linux avec Docker (le Dockerfile installe Stockfish 19) :

    docker build -t bot-echecs .
    docker run -d --restart unless-stopped -e DISCORD_TOKEN=ton_token --name bot-echecs bot-echecs

Invitation (remplacer APP_ID) :
https://discord.com/oauth2/authorize?client_id=APP_ID&scope=bot+applications.commands&permissions=52224
