import json, subprocess, sys, time, http.client
from whiteline.policy import classify
import os, tempfile, socket

def call(path, payload=None, stream=False):
    conn=http.client.HTTPConnection("127.0.0.1",PORT,timeout=120)
    try:
        conn.request("POST" if payload else "GET",path,json.dumps(payload) if payload else None,{"Content-Type":"application/json"})
        r=conn.getresponse()
        route=r.getheader("X-Optimizer-Mode")
        if stream:
            assert r.status==200, r.read()
            first=None
            chunks=[]
            for line in iter(r.readline,b""):
                if line.startswith(b"data:"):
                    first=first or time.monotonic()
                    chunks.append(line[5:].strip())
            assert chunks[-1]==b"[DONE]" and len(chunks)>3
            assert first is not None
            data=[json.loads(c) for c in chunks[:-1]]
            print("SSE",len(chunks),data[-1].keys(),flush=True)
            return route,data
        body=r.read()
        assert r.status==200,(r.status,body[:200])
        return route,json.loads(body) if "json" in r.getheader("Content-Type","") else body
    finally:
        conn.close()

def run():
    for i in range(100):
        if proc.poll() is not None: raise RuntimeError("gateway exited")
        try:
            call("/health")
            break
        except OSError: time.sleep(.2)

    models=call("/v1/models")[1]
    print("model",models["data"][0]["id"],flush=True)
    for task, mode in [("prose","base"),("code","draft"),("edit","ngram")]:
        user = prompts[task]
        body=dict(messages=[dict(role="user",content=user)],model="whiteline-local",temperature=0,
                  chat_template_kwargs={"enable_thinking":False},max_tokens=128,stream=task=="code")
        if body["stream"]:body["stream_options"]={"include_usage":True}
        start=time.monotonic()
        got,out=call("/v1/chat/completions",body,body["stream"])
        print("Elapsed including mode switch",round(time.monotonic()-start,2),flush=True)
        assert got==mode,(got,mode)
        assert call("/adaptive/status")[1]["workers"]==[mode]
        if body["stream"]:
            text="".join(x["choices"][0]["delta"].get("content","") or "" for x in out if x["choices"])
            assert out[-1]["usage"]["completion_tokens"] > 0
        else:
            text=out["choices"][0]["message"]["content"]
        assert text
        print(task, got, len(text), flush=True)
        print(call("/adaptive/status")[1]["metrics"][classify(body)],flush=True)

prompts = {
    "prose": "Explain the causes of yellow tomato leaves in 350 words.",
    "code": "Write Python code defining a dataclass for a product with 12 fields and serialization methods.",
    "edit": "Rename this function to products. Preserve every line and return all the code.\n"
            + "def records():\n" + "".join(f"    print('item {i}')\n" for i in range(40)),
}

if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            PORT = sock.getsockname()[1]
        proc = subprocess.Popen([sys.executable, "-m", "whiteline", "serve",
            os.environ["WHITELINE_TEST_MODEL"], "--adaptive", "--draft",
            os.environ["WHITELINE_TEST_DRAFT"], "--port", str(PORT),
            "--profile-dir", directory, "--backend", "cpu"])
        try:
            run()
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait()

