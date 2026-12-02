"""Route to the exit through the map's sectors, read straight from the WAD: no engine needed.

Sectors are rooms; a two-sided linedef that is not blocking is a portal between two of them. A door is a sector whose
ceiling sits on its floor, and it counts as open (the player presses USE). From the exit's sector we run Dijkstra
backwards, so every sector knows the portal to walk to next.
"""
import heapq, math, struct

EXIT_SPECIALS = (11, 52, 197)        # S1/W1 exit, W1 exit (Boom); 51/124 are secret exits
MAX_STEP = 24                        # the highest step a player walks up


class Route:
    def __init__(self, wad, level="E1M1"):
        data = open(wad, "rb").read()
        _, n, off = struct.unpack_from("<4sii", data, 0)
        lumps = [struct.unpack_from("<ii8s", data, off + 16 * i) for i in range(n)]
        names = [l[2].rstrip(b"\0").decode() for l in lumps]
        start = names.index(level)

        def lump(name, size, fmt):
            o, s, _ = lumps[names.index(name, start)]
            return [struct.unpack_from(fmt, data, o + k) for k in range(0, s, size)]

        self.v = lump("VERTEXES", 4, "<hh")
        sides = lump("SIDEDEFS", 30, "<hh8s8s8sh")
        sectors = lump("SECTORS", 26, "<hh8s8shhh")
        self.floor = [s[0] for s in sectors]
        door = [s[1] <= s[0] for s in sectors]
        self.edges = []                                        # (x1, y1, x2, y2, sector) for point-in-sector
        portals = {}                                           # sector -> [(other, midpoint)]
        self.exit = None
        for v1, v2, flags, special, tag, front, back in lump("LINEDEFS", 14, "<hhhhhhh"):
            (x1, y1), (x2, y2) = self.v[v1], self.v[v2]
            mid = ((x1 + x2) / 2, (y1 + y2) / 2)
            fs = sides[front][5]
            self.edges.append((x1, y1, x2, y2, fs))
            if special in EXIT_SPECIALS and self.exit is None:
                self.exit = (mid, fs)
            if back == -1 or back == 0xFFFF:
                continue
            bs = sides[back][5]
            self.edges.append((x1, y1, x2, y2, bs))
            if flags & 1 or fs == bs:                          # blocking line
                continue
            for a, b in ((fs, bs), (bs, fs)):
                if self.floor[b] - self.floor[a] <= MAX_STEP or door[b] or door[a]:
                    portals.setdefault(a, []).append((b, mid))
        self.portals = portals
        # Dijkstra from the exit sector over reversed edges: next[s] = (next sector, portal midpoint, distance left)
        goal_xy, goal = self.exit
        self.next = {goal: (None, goal_xy, 0.0)}
        heap = [(0.0, goal, goal_xy)]
        rev = {}
        for a, outs in portals.items():
            for b, mid in outs:
                rev.setdefault(b, []).append((a, mid))
        while heap:
            d, s, at = heapq.heappop(heap)
            if self.next[s][2] < d:
                continue
            for a, mid in rev.get(s, []):
                nd = d + math.dist(at, mid)
                if a not in self.next or nd < self.next[a][2]:
                    self.next[a] = (s, mid, nd)
                    heapq.heappush(heap, (nd, a, mid))

    def sector_at(self, x, y):
        """The sector whose boundary the ray to the right of (x, y) crosses an odd number of times."""
        hits = {}
        for x1, y1, x2, y2, s in self.edges:
            if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
                hits[s] = hits.get(s, 0) + 1
        inside = [s for s, n in hits.items() if n % 2]
        return inside[0] if len(inside) == 1 else (min(inside, key=lambda s: self.next.get(s, (0, 0, 1e9))[2]) if inside else None)

    def waypoint(self, x, y):
        """(target x, target y, path distance to the exit) or None when no route is known from here."""
        s = self.sector_at(x, y)
        if s is None or s not in self.next:
            return None
        nxt, mid, left = self.next[s]
        return mid[0], mid[1], left + math.dist((x, y), mid)


if __name__ == "__main__":
    import sys
    r = Route(sys.argv[1])
    x, y = 1056, -3616
    print("exit", r.exit, "start sector", r.sector_at(x, y))
    s = r.sector_at(x, y)
    while s is not None:
        nxt, mid, left = r.next[s]
        print(f"sector {s:3d} -> {nxt}  via ({mid[0]:.0f}, {mid[1]:.0f})  {left:.0f} left")
        s = nxt
