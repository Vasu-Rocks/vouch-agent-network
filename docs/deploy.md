# Put Vouch online

The dashboard goes on **Vercel** and the Python server goes on **Railway**. Do Railway first, because Vercel passes requests on to it. Neither needs a password, API key or payment card.

## 1. Railway (backend)

1. Sign in at https://railway.com with GitHub.
2. Create an empty project, choose **GitHub Repository**, and paste the address of this public repository.
3. In **Settings**, set these and select **Deploy**:

| Setting | Value |
|---|---|
| Start command | `python run.py website` |
| Healthcheck path | `/site` |
| Region | The nearest one |
| Replicas | 1, because each visitor's copy lives in one server's memory |

4. When it is online, select **Generate Domain** under **Networking**. Open that address with `/site` at the end. It should show `{"public":true}`.
5. Put the address in both places in [vercel.json](../vercel.json), then commit and push.

Hosted this way, the server shows no pages. Its own address gives only a short message.

## 2. Vercel (frontend)

1. Sign in at https://vercel.com with GitHub.
2. Select **Add New**, then **Project**. Import the repository, or upload a folder that holds only `vercel.json` and `vouch/static`. An uploaded site must be uploaded again after each change.
3. Leave every setting as it is, because [vercel.json](../vercel.json) already has them. Select **Deploy**.
4. Open the address in a private window. Select **Use the example reviews**, then **Start**.

## How the public website works

- Every visitor gets a private copy of Vouch, with its own agents, files, controls and AI choice. Visitors cannot see each other's work.
- A copy is deleted after 20 quiet minutes, after 3 hours, or when the server restarts.
- A visitor can enter their own Claude API key in Settings. It passes through Vercel and Railway, and stays only in the memory of that visitor's copy.
- Ollama is not offered there, because it runs on a person's own computer.
- At most 6 copies run at once, and each has limits on requests, files and jobs. They are at the top of [website.py](../website.py).

## Good to know

- Railway's trial gives $5 of credit for 30 days. The server stops when the credit is used up.
- To try the public version on your own computer, run `python run.py website` and open http://127.0.0.1:8000. There it also shows the dashboard.
