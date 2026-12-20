OVERDRAW LOBBY SERVER

What it does: gives co-op and Versus a 5 letter code that works from any house whatever your router says, counts how many people are in each Versus mode, and finds you a match.
It keeps no accounts and saves nothing.

PUT IT ONLINE FOR FREE (about 10 minutes)
1. Make a free account at github.com. Press New repository, name it overdraw-lobby, and create it.
2. On the new page choose "uploading an existing file" and drop in server.py, requirements.txt and render.yaml. Press Commit changes.
3. Make a free account at render.com and sign in with GitHub.
4. Press New, then Web Service, and pick overdraw-lobby.
   Build command: pip install -r requirements.txt
   Start command: python server.py
   Plan: Free
5. Press Deploy. After a minute or two you get an address like https://overdraw-lobby.onrender.com
   Open it. It should say "Overdraw lobby server. 0 online".
6. Send Claude that address. It gets built into the game, so everyone you give the installer to is connected.

GOOD TO KNOW
A free server falls asleep when nobody has used it for 15 minutes. The first person back waits about a minute for the counts to show up.
Everybody needs the same version of the game.
