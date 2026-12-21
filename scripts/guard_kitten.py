"""Check the pinned source before adding numerical guards in the Kitten CLI."""
from pathlib import Path

path = Path("tools/kitten-tts/sampling.h")
source = path.read_text()
for marker, guard in (
    ("    if(!history.empty() && s.run_penalty!=0) {",
     """    // Modified by Sal0 Voz: reject NaN before std::nth_element and std::sort.
    for (float x : scores) if (std::isnan(x) || x == std::numeric_limits<float>::infinity())
        throw std::runtime_error("invalid logits");"""),
    ("        float peak=scores[order.back()];",
     """        // Modified by Sal0 Voz: never dereference an empty candidate vector.
        if (order.empty()) throw std::runtime_error("no valid logits");"""),
):
    if source.count(marker) != 1:
        raise RuntimeError("Unexpected Kitten sampler source")
    source = source.replace(marker, guard + "\n" + marker)
path.write_text(source)
