"""Person matching on the Mac's CPU. `python -m vs.reid` adds vectors to already indexed videos."""
import hashlib
from dataclasses import replace
from pathlib import Path

import numpy as np

WEIGHTS = Path("data/models/osnet_ain_msmt17.pth")
# the one file whose contents were inspected: the old format cannot use torch's safe loader
SHA256 = "8a07e8da38946f7cee37f4561617bf8b6d2fe8f3a4027852893ea092e46d919f"


def load_embedder(weights: Path = WEIGHTS):
    if hashlib.sha256(weights.read_bytes()).hexdigest() != SHA256:
        raise ValueError(f"{weights} is not the expected person-matching weights file")
    import torch
    from PIL import Image

    from vs.vendor.osnet_ain import osnet_ain_x1_0

    state = torch.load(weights, map_location="cpu", weights_only=False)
    state = {k.removeprefix("module."): v for k, v in state.get("state_dict", state).items() if "classifier" not in k}
    net = osnet_ain_x1_0(num_classes=1, pretrained=False).eval()
    result = net.load_state_dict(state, strict=False)
    if result.unexpected_keys or any("classifier" not in k for k in result.missing_keys):
        raise ValueError("Person-matching weights do not fit the model")
    mean = torch.tensor([0.485, 0.456, 0.406])[:, None, None]
    std = torch.tensor([0.229, 0.224, 0.225])[:, None, None]

    def embed(paths: list[Path]) -> list[np.ndarray]:
        images = [np.array(Image.open(p).convert("RGB").resize((128, 256))) for p in paths]
        batch = torch.stack([(torch.from_numpy(i).permute(2, 0, 1) / 255 - mean) / std for i in images])
        with torch.no_grad():
            return list(torch.nn.functional.normalize(net(batch), dim=1).numpy())

    return embed


def add_person_vectors(tracks: list, embed) -> list:
    return [
        replace(t, person_vec=np.mean(embed(t.crops), axis=0)) if t.label == "person" and t.crops else t
        for t in tracks
    ]


def main():
    from vs.join import join_tracks
    from vs.store import Store

    store, embed = Store(Path("data")), load_embedder()
    for video in store.videos(indexed=True):
        before = store.tracks([video.id])
        after = join_tracks(add_person_vectors(before, embed))
        store.save_tracks(video.id, after)
        print(f"{video.path.name}: {len(before)} -> {len(after)} tracks")


if __name__ == "__main__":
    main()
