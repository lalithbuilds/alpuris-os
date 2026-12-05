# ALPURIS OS Demo Guide

## Live Screenshots

![ALPURIS OS 3D Holographic Sector Beacons](assets/bengaluru_glm_upgraded_graphics.png)
![ALPURIS OS Dynamic Monsoon Storm Lightning](assets/bengaluru_flythrough_verified.png)
![ALPURIS OS Live Viewport](../static/live_3d_viewport.png)

## Headless Demo Command

Run a single 100-citizen simulation step headlessly and print citizen count and GDP telemetry without starting the HTTP server:

```bash
python3 -c "import world_engine; w = world_engine.LivingWorld(); state = w.step(); print('citizens:', len(w.personas), 'tick:', w.tick_count)"
```

## Full 3D WebGL City Launch

```bash
python3 server.py
# Open http://127.0.0.1:9090 in a WebGL2 browser
```
