"""Person matching on the Mac's CPU. `python -m vs.reid` recalculates the vectors of indexed videos."""
from dataclasses import replace
from pathlib import Path

import numpy as np

# CLIP-ReID ViT-B/16 trained on MSMT17, from the "ViT-CLIP-ReID" link at github.com/Syliz517/CLIP-ReID
WEIGHTS = Path("data/models/clipreid_msmt17_vitb16.pth")
PREFIX = "image_encoder."


def load_embedder(weights: Path = WEIGHTS):
    import torch
    from PIL import Image

    from vs.vendor.clip_vit import ImageEncoder

    state = torch.load(weights, map_location="cpu", weights_only=True)  # refuses anything that would run code
    state = {k.removeprefix("module."): v for k, v in state.items()}
    net = ImageEncoder()
    net.load_state_dict({k.removeprefix(PREFIX): v for k, v in state.items() if k.startswith(PREFIX)})
    net.eval()

    def embed(paths: list[Path]) -> list[np.ndarray]:
        images = [np.array(Image.open(p).convert("RGB").resize((128, 256), Image.BICUBIC)) for p in paths]
        batch = torch.stack([torch.from_numpy(i).permute(2, 0, 1) / 127.5 - 1 for i in images])
        with torch.no_grad():
            return list(torch.nn.functional.normalize(net(batch), dim=1).numpy())

    return embed


def add_person_vectors(tracks: list, embed) -> list:
    return [
        replace(t, person_vec=np.mean(embed(t.crops), axis=0)) if t.label == "person" and t.crops else t
        for t in tracks
    ]


def refresh(store, embed) -> int:
    """Recalculate appearance vectors of indexed videos; entries and saved answers stay as they are."""
    count = 0
    for video in store.videos(indexed=True):
        for track in add_person_vectors(store.tracks([video.id], "person"), embed):
            if track.person_vec is not None:
                store.save_person_vec(track.id, track.person_vec)
                count += 1
    return count


def main():
    from vs.store import Store

    print(f"{refresh(Store(Path('data')), load_embedder())} person entries updated")


if __name__ == "__main__":
    main()
