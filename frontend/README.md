# Farsight frontend

Follow the [project setup](../README.md#run-it-locally) to start the API. Run these commands in `frontend/`.

| Task | Command |
| --- | --- |
| Install dependencies | `npm ci` |
| Start [Next.js](http://localhost:3000) | `npm run dev` |
| Run unit tests | `npm test` |
| Build for production | `npm run build` |
| Serve the build | `npm start` |

Development requests to `/api/` go to `http://127.0.0.1:8000`. Set `FARSIGHT_API_ORIGIN` to a trusted HTTPS backend origin before building for Vercel. Keep the admin token and Riot key on the backend.

## Browser tests

With Next.js running, open a second terminal in this directory and run the following in a Python virtual environment.

```bash
python -m pip install 'playwright>=1.50,<2'
python -m playwright install chromium
npm run test:browser
```

The tests use local fixtures and a dummy credential. Set `FARSIGHT_TEST_URL` for another local port or `CHROMIUM_PATH` to use an installed Chromium binary.
