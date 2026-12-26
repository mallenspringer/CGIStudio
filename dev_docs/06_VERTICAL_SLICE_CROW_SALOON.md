# 06 — Vertical Slice 1: "Crow in the Saloon" (5-Shot Director's Breakdown)

## 1. Creative Brief
A moody, stylized **5-shot interior Western sequence (~17 seconds total @ 24fps)** featuring an **anthropomorphic crow in cowboy garb** pushing through batwing doors and striding into a dusty old Western saloon. Pure 3D animation (no music-sync yet—audio/beat-sync layers cleanly on top in M6).

---

## 2. Shared Set & Character Assets (Only 2 Hero Builds!)

### Asset A: `saloon_interior` (One Reusable Interior Set)
- **Dimensions:** `~8m` wide (`X: -4..+4`), `~12m` deep (`Y: -6..+6`), `~3.8m` ceiling (`Z: 0..3.8`).
- **Key Architectural & Prop Elements (all procedurally built in `build_saloon_interior.py`):**
  - Planked wooden floorboards with subtle bevel/roughness variation and raised threshold at `Y = -5.5`.
  - **Swinging Batwing Saloon Doors** at `Y = -5.5` with animated hinge empties (`Door_Left_Hinge`, `Door_Right_Hinge`) so Shot 01 pushes them open smoothly.
  - **Long Mahogany Bar Counter** along `+X` (`X = +2.4`) with brass footrail, shelves, bottles, and glasses.
  - **4 Round Wooden Tables + Chairs** along `-X` and center-left, plus **3 Bar Stools**.
  - **Hanging Oil Lanterns** (emissive glass cores + metal frames) motivating warm practical light.
  - **Exterior Daylight Portal** behind the batwing doors (bright sun-washed porch backdrop plane + high-energy doorway `SPOT` casting crisp slatted shadows across the floor).

### Asset B: `cowboy_crow` (Articulated Rigged Character)
- **Height:** `~1.75m` (plus hat).
- **Visual Silhouette (critical for dark feathers in moody lighting):**
  - Matte charcoal-iridescent crow head, sharp sculpted dark beak, expressive pale/amber eyes (catchlights!), subtle tail feathers poking below coat.
  - **Tan/Dusty Leather Duster Coat** over dark vest + **crimson bandana** (high contrast against dark wood and dark feathers!).
  - **Wide-Brim Weathered Cowboy Hat** parented to a dedicated `Hat_Ctrl` bone so the crow can tip/tilt the brim in Shot 03!
  - **Wing-Arms** ending in articulated sleeves + gloved/taloned hands; **Leather Cowboy Boots with brass spurs**.
- **Clean Named Armature (`CowboyCrow_Rig`):**
  - `Root`, `Pelvis`, `Spine`, `Chest`, `Neck`, `Head`, `Beak_Lower`, `Hat_Ctrl`, `Shoulder_L/R`, `UpperArm_L/R`, `Forearm_L/R`, `Hand_L/R`, `Thigh_L/R`, `Shin_L/R`, `Foot_L/R`, `Tail`.
  - Zero overly complex facial rigs in Slice 1—expressive storytelling via **silhouette, head tilt, beak snap, hat brim tip, and posture**.

---

## 3. Five-Shot Breakdown (Total: `408 frames` = `17.0s` @ 24fps)

| Shot | Frames (Duration) | Framing & Lens | Camera Movement | Blocking & Action | Lighting & Grade |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`shot_01`** *Batwing Silhouette* | `96f` (`4.0s`) | Wide establishing from mid-saloon (`28mm`, `f/4.0`) | Slow dolly-in (`0.2m/s`) | Batwing doors swing open at frame 18; Cowboy Crow steps onto threshold in crisp backlit silhouette, pauses as doors sway back. | `western_saloon` (`rim_boost: 1.5`), strong cool doorway shaft vs warm interior practicals, AgX Medium High Contrast. |
| **`shot_02`** *Spurred Boot Step* | `60f` (`2.5s`) | Low-angle floor insert (`35mm`, `f/2.2`, camera `0.22m` off floor) | Slight lateral track following foot | Crow's right spurred boot plants firmly onto sunlit dusty floorboards; duster hem sweeps past frame. | Strong low doorway shaft grazing floor planks, shallow DOF isolating brass spur. |
| **`shot_03`** *Hat Brim Tilt* | `84f` (`3.5s`) | Medium close-up hero shot (`85mm`, `f/2.0`, focus on `Head`) | Subtle steadicam push-in (`add_handheld_shake: steadicam`) | Crow's gloved hand reaches up, tips cowboy hat brim slightly upward; head turns subtly, catching warm lantern glint in eye and beak edge. | Motivated warm lantern key (`CGI_BarLanternKey`) + cool doorway rim separating charcoal feathers from dark wall. |
| **`shot_04`** *Stride to the Bar* | `96f` (`4.0s`) | Medium tracking / 3/4 front-side (`50mm`, `f/2.8`) | Handheld walk-along track (`add_handheld_shake: handheld`) | Crow strides confidently past two empty wooden tables toward the mahogany bar, duster swaying, scanning the quiet room. | Passing through alternating pools of cool doorway light and warm lantern light. |
| **`shot_05`** *Coin on the Bar* | `72f` (`3.0s`) | Close-up on bar counter (`85mm`, `f/2.0`, focus on hand/bar) | Slow dramatic push-in | Crow arrives at bar; gloved hand sets a gleaming brass coin onto the wood and taps it once; head/hat brim rises at top of frame. | Warm golden oil-lantern pool on wood & brass coin, deep moody background bokeh, AgX High Contrast. |

---

## 4. Slice 1 Acceptance Criteria
1. Both `saloon_interior.glb` and `cowboy_crow.glb` (with visible `CowboyCrow_Rig` bones) inspect cleanly in CGIStudio's **Model View**.
2. All 5 shots render `540p` blocking proxies on the GTX 1660 Ti and play continuously in the **NLE View** across distinct **Scenes**, **Shots**, **Video**, **Annotations**, and **Audio** rows.
3. Director queues at least **two drawn frame annotations** while rendering is active (no UI freeze), invoking `cgi_studio_cinematography`, and sees the modified shots refresh automatically.
4. Director authors at least **one reusable homebrew plugin** (e.g., `western_dust_motes` or `cowboy_walk_cycle`) from chat/annotation into `cgi-studio-kit`, verifies it appears in the UI picker, and sees its effect rendered in the short.
5. Clicking **Export MP4** produces a clean, playable 17-second 5-shot `.mp4` verified by `ffprobe`.
