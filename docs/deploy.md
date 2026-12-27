# Put Vouch online

The dashboard goes on **Vercel** and the Python server goes on **Render**. Render runs only the backend: its own address shows a short message, not the dashboard. Both have a free plan, but Render may ask for a card to check who you are. Do Render first, because Vercel passes requests on to it.

## 1. Render (backend)

1. Sign in at https://render.com with GitHub.
2. Select **New**, then **Web Service**, and enter the repository's address under **Public Git Repository**.
3. Copy the settings from [render.yaml](../render.yaml): the name, both commands, `PYTHON_VERSION`, and the health check under **Advanced**. Choose the **Free** plan, because Render may preselect a paid one. Then deploy, and wait until it is live.
4. Open the service's address and add `/site`. It should show `{"public":true}`.

The address should be `https://vouch-agent-network.onrender.com`. If Render gave you a different one, put it in both places in [vercel.json](../vercel.json), then commit and push.

## 2. Vercel (frontend)

1. Sign in at https://vercel.com with GitHub.
2. Select **Add New**, then **Project**, and import the same repository.
3. Leave every setting as it is. [vercel.json](../vercel.json) already has them. Select **Deploy**.
4. Open the address in a private window. Select **Use the example reviews**, then **Start**.

No passwords, API keys or settings are needed on either site.

## How the public website works

- Every visitor gets a private copy of Vouch, with its own agents, files, controls and AI choice. Visitors cannot see each other's work.
- A copy is deleted after 20 quiet minutes, after 3 hours, or when the server restarts.
- A visitor can enter their own Claude API key in Settings. It passes through Vercel and Render, and stays only in the memory of that visitor's copy.
- Ollama is not offered there, because it runs on a person's own computer.
- At most 6 copies run at once, and each has limits on requests, files and jobs. They are at the top of [website.py](../website.py).

## Good to know

- Render's free plan sleeps after 15 minutes without visitors. The next visitor waits about a minute, and the page says so. Open the site shortly before you show it.
- The free server is slow. The "Faking good reviews" test takes about 10 seconds on a laptop and can take over a minute there.
- To try the public version on your own computer, run `python run.py website` and open http://127.0.0.1:8000.
