# Pod service

1. Pick a GPU with 80 GB (the checking model alone is about 56 GB) and 100 GB of disk. Look at the hourly price and agree to it before creating the pod.
2. Copy only `pod/` to the pod: `scp -r pod root@<host>:/workspace/`, then the person-matching weights:
   `scp data/models/osnet_ain_msmt17.pth root@<host>:/workspace/pod/osnet_ain_x1_0_msmt17.pt`
3. On the pod: `cd /workspace && pip install --break-system-packages -r pod/requirements.txt && python -m pod.server`
4. On the Mac, leave this running: `ssh -N -L 8765:127.0.0.1:8000 root@<host>`
5. When finished, stop and **delete** the pod so nothing keeps billing or keeps data.

For agents, `AGENT_ONLY=1 python -m pod.server` needs an 80 GB card and `pip install -r pod/requirements.txt`, but no person weights.

For Find and count only, `FIND_ONLY=1 python -m pod.server` loads just the detector and fits a 24 GB card. Copy no weights; `pip install transformers==5.27.1 fastapi uvicorn python-multipart pillow numpy` is enough. The app uses it whenever the tunnel is up and looks on the Mac otherwise.

To only index videos, `INDEX_ONLY=1 python -m pod.server` skips the checking model and fits a 48 GB card.

Model weights download on first start. Uploaded video is removed after each request.
