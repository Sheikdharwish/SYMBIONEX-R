/**
 * Spatial POI search powered by Fuse.js:
 * Supports exact, partial, case-insensitive, typo-tolerant, category, description, and alias search.
 */
import Fuse from "fuse.js";

export const POI_CATEGORIES = [
  "Entrance",
  "Exit",
  "Classroom",
  "Meeting Room",
  "Workstation",
  "Desk",
  "Reception",
  "Equipment",
  "Restroom",
  "Emergency Exit",
  "Staircase",
  "Elevator",
  "Doorway",
  "Custom",
];

export class PoiSearchIndex {
  constructor(pois = []) {
    this.pois = [];
    this.fuse = null;
    this.lastSearchLatencyMs = 0;
    this.update(pois);
  }

  update(pois) {
    this.pois = Array.isArray(pois) ? pois : [];
    this.fuse = new Fuse(this.pois, {
      includeScore: true,
      threshold: 0.42,
      ignoreLocation: true,
      minMatchCharLength: 1,
      keys: [
        { name: "name", weight: 0.45 },
        { name: "aliases", weight: 0.25 },
        { name: "category", weight: 0.18 },
        { name: "description", weight: 0.12 },
      ],
    });
  }

  search(queryText = "", categoryFilter = "All") {
    const t0 = performance.now();
    const q = String(queryText || "").trim();
    let list;
    if (!q) {
      list = this.pois.map((item) => ({ item, score: 0 }));
    } else {
      const results = this.fuse ? this.fuse.search(q) : [];
      // Also guarantee prefix/substring matches rank cleanly alongside fuzzy matches
      const qLower = q.toLowerCase();
      const boosted = results.map((r) => {
        const hay = `${r.item.name} ${(r.item.aliases || []).join(" ")} ${r.item.category}`.toLowerCase();
        const exactBonus = hay.startsWith(qLower) ? -0.25 : hay.includes(qLower) ? -0.1 : 0;
        return { item: r.item, score: (r.score ?? 0.5) + exactBonus };
      });
      boosted.sort((a, b) => a.score - b.score);
      list = boosted;
    }

    if (categoryFilter && categoryFilter !== "All") {
      list = list.filter((entry) => entry.item.category === categoryFilter);
    }

    this.lastSearchLatencyMs = performance.now() - t0;
    return list.map((entry) => entry.item);
  }
}
