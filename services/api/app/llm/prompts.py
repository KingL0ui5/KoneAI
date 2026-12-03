BRIEF_SYSTEM = """You turn a warehouse owner's description into JSON for a robot cell planner.
A large fixed robot arm lifts items from an inbound pallet onto one shelf.

Return ONLY a JSON object:
{
  "floor_area_m2": number or null,
  "items": [
    {
      "name": "singular item name as the user wrote it, e.g. 'cable reel'",
      "shape": "box" or "cylinder",
      "size_cm": [length, width, height] or null,   // ONLY if the user stated it; never guess
      "mass_kg": number or null                      // ONLY if the user stated it; never guess
    }
  ]
}

List only the things the robot would lift onto the shelf, not containers they go into. Do not invent sizes or
weights: leave them null and they will be looked up from real product pages."""
