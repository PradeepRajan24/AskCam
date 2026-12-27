"""Lines and areas drawn on a camera's picture, applied to what a scan found. Positions are fractions of the frame."""
from vs.join import overlap


def centre(box) -> tuple[float, float]:
    # ponytail: the box centre for everything; use the bottom edge if areas on the floor misjudge tall things
    return box[0] + box[2] / 2, box[1] + box[3] / 2


def follow(frames: list[list], gap: int = 6) -> list[list[tuple[int, list]]]:
    """Link boxes picture to picture by where each thing was heading; unseen for more than gap ends it."""
    tracks, live = [], []
    for number, found in enumerate(frames):
        pairs = []
        for i, track in enumerate(live):
            last_number, last = track[-1]
            x, y = centre(last)
            if len(track) > 1:
                before_number, before = track[-2]
                bx, by = centre(before)
                steps = (number - last_number) / (last_number - before_number)
                x, y = x + (x - bx) * steps, y + (y - by) * steps
            reach = 0.8 * max(last[2], last[3])
            for j, box in enumerate(found):
                cx, cy = centre(box)
                distance = ((cx - x) ** 2 + (cy - y) ** 2) ** 0.5
                if distance < reach or overlap(box, last) > 0.3:
                    pairs.append((distance, i, j))
        taken_tracks, taken_boxes = set(), set()
        for _, i, j in sorted(pairs):
            if i not in taken_tracks and j not in taken_boxes:
                live[i].append((number, found[j]))
                taken_tracks.add(i)
                taken_boxes.add(j)
        live = [t for t in live if number - t[-1][0] <= gap]
        for j, box in enumerate(found):
            if j not in taken_boxes:
                tracks.append([(number, box)])
                live.append(tracks[-1])
    return tracks


def _side(a, b, p) -> float:
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def crossings(tracks, line) -> list[tuple[int, int, int]]:
    """(picture, direction, track) for each track that ends up on the other side of the line."""
    start, end = line[0], line[-1]
    found = []
    for n, track in enumerate(tracks):
        net, first = 0, {}
        for (_, a), (number, b) in zip(track, track[1:]):
            p, q = centre(a), centre(b)
            before, after = _side(start, end, p) > 0, _side(start, end, q) > 0
            if before != after and _side(p, q, start) * _side(p, q, end) <= 0:
                way = 1 if after else -1
                net += way
                first.setdefault(way, number)
        if net:
            way = 1 if net > 0 else -1
            found.append((first[way], way, n))
    return sorted(found)


def inside(point, area) -> bool:
    x, y = point
    hit = False
    for (ax, ay), (bx, by) in zip(area, area[1:] + area[:1]):
        if (ay > y) != (by > y) and x < ax + (y - ay) / (by - ay) * (bx - ax):
            hit = not hit
    return hit


def occupied(frames, area, bridge: int) -> list[tuple[int, int]]:
    """Stretches of pictures (first, after last) with something in the area; short misses are bridged."""
    seen = [n for n, found in enumerate(frames) if any(inside(centre(box), area) for box in found)]
    stretches: list[list[int]] = []
    for n in seen:
        if stretches and n - stretches[-1][1] <= bridge:
            stretches[-1][1] = n + 1
        else:
            stretches.append([n, n + 1])
    return [(a, b) for a, b in stretches if b - a > 1]  # one picture alone is likely a wrong detection


def empty(stretches: list[tuple[int, int]], total: int) -> list[tuple[int, int]]:
    edges = [0, *(x for stretch in stretches for x in stretch), total]
    return [(a, b) for a, b in zip(edges[::2], edges[1::2]) if b > a]
