# Release v1.2.23 — Stable Capacity + Local Chat Integration

- STRICT Capacity probes use isolated ephemeral loopback ports instead of LM Studio managed `:1234`.
- Cleanup verifies the exact probe port is released before the next profile.
- `PORT_COLLISION` is `INVALID_RUN`, not model/hardware failure.
- Selection is split into Best Quality / Reliability / Speed / Efficiency / Best 7B / Recommended Daily.
- Daily recommendation is quality-gated before efficiency ranking.
- Successful STRICT Capacity cards transfer exact settings into Local Model Chat.
- Pyramid & Guide overlays live Capacity/Chat evidence; Acceptance Center remains the formal source of truth.
