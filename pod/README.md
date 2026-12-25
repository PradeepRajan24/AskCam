# Pod service

1. Pick a GPU with 24 GB. Look at the hourly price and agree to it before creating the pod.
2. Copy only `pod/` to the pod: `scp -r pod root@<host>:/workspace/`
3. On the pod: `cd /workspace && pip install --break-system-packages -r pod/requirements.txt && python -m pod.server`
4. On the Mac, leave this running: `ssh -N -L 8000:127.0.0.1:8000 root@<host>`
5. When finished, stop and **delete** the pod so nothing keeps billing or keeps data.

Model weights download on first start. Uploaded video is removed after each request.
