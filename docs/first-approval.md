# Make your first approval

You’ll play both sides: a sample agent asks **“Run the unit tests?”** and you approve it in your browser. The terminal will print `approved` and exit without running a command.

You’ll need Python 3.10 or newer, Bash (available on macOS, Linux, and in WSL), and a copy of the source. Unzip the source if you downloaded it. Open a terminal in the folder containing `README.md` and `pyproject.toml`.

## 1. Start wax-review

If you already started it from the README, skip to step 2. Otherwise, create and activate a virtual environment in the checkout.

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install .
python3 -m wax_review init
python3 -m wax_review serve
```

Save the administrator key from the first command somewhere private. Leave this terminal running. The second command serves the workspace at [http://127.0.0.1:3000](http://127.0.0.1:3000).

## 2. Create two tokens

Open the workspace in your browser. Paste the administrator key into **Workspace token**, choose **Open workspace**, then open **Access**.

| In **Role**, choose | In **Name**, enter | What this token does |
| --- | --- | --- |
| Agent | Demo agent | Lets the terminal ask for permission |
| Reviewer | Demo reviewer | Lets you answer in your browser |

For each row, choose **Create credential**, use **Copy token** to save it privately with its role, then select **Done**. Each token is shown only once.

## 3. Send a request

Open a **second terminal** in the same folder. Start Bash and set the workspace address:

```sh
bash
```

```bash
export WAX_REVIEW_URL=http://127.0.0.1:3000
read -rsp 'Paste the AGENT token and press Enter: ' WAX_REVIEW_AGENT_TOKEN && echo && export WAX_REVIEW_AGENT_TOKEN
```

Paste the **agent** token at the prompt and press Enter. The terminal hides the characters as you paste. Then run:

```sh
python3 -m wax_review approve "Run the unit tests?" --tool-command "python3 -m unittest discover -s tests"
```

The terminal prints a `Review:` link and waits. Keep it open.

## 4. Approve it

Open the `Review:` link in a **private browser window** so you can stay signed in as administrator in your regular window. Paste the **reviewer** token, choose **Open workspace**, read the command, and choose **Approve once**.

Return to the second terminal. You should see:

```text
approved
```

To try a free-text question in that terminal, run `python3 -m wax_review ask "Which branch should I use?"`. Open its link in the reviewer window, type `main`, and choose **Send answer**. The terminal prints `main`.

## When you're done

Type `exit` in the second terminal to leave the Bash session holding the agent token. Press **Ctrl+C** in the first terminal to stop the server. Next time, run only `python3 -m wax_review serve`. Your workspace and tokens are saved.

| If you see… | Try this |
| --- | --- |
| `No module named wax_review` | Open the folder containing `pyproject.toml` and rerun the command. |
| “Workspace already exists” | Skip `init` and run `serve`. If you lost the administrator key, run `python3 -m wax_review admin-key` on this computer. It prints a new key, and the previous administrator key stops working. |
| “Waiting for a reviewer” with no approval button | Open the request in a private window and sign in with the **reviewer** token. |
| An expired request | Run the `approve` command again and open the **new** link. The sample request waits five minutes. |

Ready for real chats? [Set up the team's HTTPS address](hosting.md), then [connect a chat](channels.md).
