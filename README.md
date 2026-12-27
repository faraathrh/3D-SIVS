# 3D-SIVS: 3D Steganography Integrity Verification System

Install once:  `pip install -r requirements.txt`      Run:  `python main.py`   (from this folder)

The **NEXT STEP** bar under the title always says what to click next. Hover any button for a tip.
Buttons stay clickable: if a step is missing, the system explains it and offers to do it for you.

## What files the system can read
| File | Needed? | Used for |
|---|---|---|
| `.obj` | one of `.obj` / `.fbx` | the 3D model |
| `.fbx` (binary) | one of `.obj` / `.fbx` | also a model: it is **converted to `.obj` + `.mtl`** when opened (into `workspace/`), and everything else works on that `.obj` |
| `.mtl` | for colours | materials, in the same folder as the `.obj` |
| texture images (`.png .jpg .jpeg .bmp .tga .tif .webp .dds`) | for textured surfaces | pictures the `.mtl` refers to (often in a `Texture` folder) |
| `.zip` | optional | a package holding the files above; **Upload model** unpacks it for you |

Not read: `.blend .max .3ds .dae .glb .stl .ply`. Export them to `.obj` + `.mtl` (with the texture images) first.

**A cut-down `.obj`.** Some download sites ship an `.obj` that has lost polygons and materials (for example a car with no tyres,
no window glass and no lights) next to an `.fbx` that holds the whole model. When the `.fbx` beside an `.obj` has clearly more
polygons, the system says so and offers *Use the complete .fbx model*. The converted model has the same size, position and
orientation as the `.obj` (checked to 2 micrometres on a real model), plus the missing parts and their colours and transparency.

**After Upload model**, the *Materials* tab lists every material, its colour, the texture image it needs and whether that image
was found. If images are missing (surfaces show grey): click **Add texture folder...**, choose the folder that holds the images
(usually `Texture`), and the model reloads with its materials. A zip is unpacked into `workspace/<name>_<id>/`; nothing is ever overwritten.
A missing image that affects only a handful of triangles is reported but not treated as a problem.
Use *View > Inside* to look around a room from the inside.

## What the system does
| Button | Who | What happens |
|---|---|---|
| Upload model | everyone | Opens a `.obj` model **or a `.zip` package** and shows it with its own colours, materials and textures |
| Embed signature | sender | Hides an integrity signature in the model and saves a new file |
| Verify integrity | receiver / sender | AUTHENTIC or TAMPERED. Works on a model you just signed, or on a signed file you uploaded |
| Embed message | sender | Hides a short text using a key, **robust** (survives resize / rotate / move) or **fragile**, optionally encrypted; saves a new file |
| Extract message | receiver | Opens a stego file, takes the key, shows the text; compares with the original if you paste it |
| Simulate scaling attack | sender | Enlarges/shrinks the stego model and measures how much of the message survives |
| Simulate rotation attack | sender | Rotates the stego model about X, Y or Z (1, 15, 45, 90, 180 degrees) and measures how much of the message survives |
| Simulate translation attack | sender | Moves the stego model along X, Y or Z (1%, 10%, 100% of its size) and measures how much of the message survives |

## Coloured models
* The viewer's **Original colours** style shows the model's own colours: per-vertex colours (`v x y z r g b`), material colours
  (`.mtl`), textures (`map_Kd` + `vt`) and see-through parts such as glass (`d` in the `.mtl`). It is selected automatically
  when a coloured model is loaded. *Solid*, *Solid + edges*, *Wireframe* and *Points* ignore colours on purpose.
* A coloured model is the `.obj` **plus its `.mtl` file and texture images**. They must be in the same folder as the `.obj`
  (a sub-folder such as `textures/` is fine). The system also copes with differently spelled or capitalised file names,
  `+` / `%20` / spaces, and many image formats (jpg, png, tga, bmp, tif, webp, dds).
* **The Model card (right) and the Activity log say exactly what was found or what is missing**, for example
  *"the material file 'x.mtl' was not found"* or *"texture image(s) not found: body.jpg"*. If a model shows in plain blue,
  read that message.
* **Models that come without a `.mtl`** (typical of free downloads that ship `.obj` + `.fbx` + `.blend`): the system reads the
  colours, transparency and texture names from the `.fbx` in the same folder. Keep the `.fbx` next to the `.obj` when you load it.
  When you save a signed or stego file it writes a real `.mtl` next to it, so the copy you send keeps its colours and does not need the `.fbx`.
* **Model lying on its side?** Use the *Y up / Z up* box above the viewer (most `.obj` files are Y up; many CAD and 3ds Max files are Z up).
* Models are lit with three lights (key, fill, back) so surfaces show their shape; without this every model looks like a flat cut-out.
* The system copies the `.mtl` and texture files next to every file it saves, so colours are not lost.
  **When you send a model to someone, send the whole folder (or a zip).**
* *Side by side* shows the original and the modified model together; **Save image** saves both in one picture
  (evidence that the two look the same to the eye).

## Integrity signature
* SHA-256 over **every vertex and every face**, hidden inside the model. Nothing to type in, no extra file (`_meta.json` is gone).
* The last digit of every coordinate is excluded from the hash (that is where hidden data lives), so the signature and the
  secret message can share one file. Colours, normals, UVs and comments are not part of the signature.
* Detects: any vertex moved by about 0.00001 or more, deleted or changed faces. A shift of 0.000001 is caught only about half the time.
* An optional key (HMAC) exists in the code (`compute_signature(geo, key)`) for future "extra security" work; the application does not use it.
  Without a key, someone who edits a model could re-sign it; the signature proves "unchanged since signed", not "signed by me".

## Secret message: two ways to hide it
| | **Robust** (default) | **Fragile** |
|---|---|---|
| Where a bit is hidden | in each vertex's **distance from the model's centre, divided by the model's own average distance** | in the **last digit** of one coordinate |
| Survives resizing, rotating, moving | **yes** (tested: x0.5 to x3, any rotation, any move, all together) | **no** (even x1.000001 destroys it) |
| Survives saving, copying, emailing | yes | yes |
| Change to the model | up to about 0.3 mm on a car (0.005 % of its size), invisible | about a millionth of a metre |
| Capacity | each bit is stored 5-15 times, so less: about 5.8 KB on a 330,000-vertex car, 98 bytes on a 4,900-vertex sphere | about 120 KB on the car |
| Needs | a model with enough vertices and not tiny (the dialog says why robust is unavailable) | any model |
| Does NOT survive | stretching one axis only, cutting parts off, remeshing, a re-export that reorders the vertices | any change at all |

* **How robust mode works.** Resizing, rotating or moving a model changes its centre and its average size *with* it, so the ratio
  "distance from the centre / average distance" does not change. A bit is written by nudging the vertex along the line to the centre
  until the ratio lands on a "0 point" or a "1 point" of a fine grid, and read by seeing which is nearer. Each bit is stored in many
  vertices, which vote, and vertices at the same position move together so no cracks appear.
* **Which mode was used is detected automatically** when you click Extract message. Only the sender chooses.
* The **key** decides WHERE the bits go (a key-seeded shuffle) in both modes. **Encryption** (tick box) is AES-256-GCM, same key.
* **Order matters for the signature:** robust mode changes the shape slightly, so a signature made with it describes the FINAL model
  (the system does this for you). After a resize the signature correctly says *tampered* while the robust message still survives:
  you learn both that the model was changed and what it said.
* Hidden data = marker (`SV` plain / `SE` encrypted) + length + body + CRC-32, in both modes. The first 171 vertices are reserved
  for the integrity signature.
* Fragile capacity = (3 x vertices - 512) / 8 - 8 bytes (44 less if encrypted), at most 65,535.

## The three results for the report
1. **Looks the same to the eye** - Side by side + *Save image*. (A survey of ~30 people is done outside the software.)
2. **A computer can tell them apart** - *Geometry vs. original* card and the *Secret message* tab: number of modified vertices, max/mean shift.
3. **How much of the message survives** - *Scaling attack* tab: factor 1 (no change) is the baseline (100 %); each other factor shows
   receiver can extract / hidden bits intact / characters correct. **Export CSV** saves the table.

## Scaling attack
**Simulate scaling attack** works on ANY stego model, not only one made in the current session: choose the file (it starts with
the loaded model), type its message key, and pick the standard sweep or one scale factor. The message found in the untouched file
is the reference. Results go into the *Scaling attack* tab (factor 1 = no change = baseline).

**Saving the attacked file.** Tick *Save the attacked model as a file after the test* (one factor), or after any test select a row
and click **Save attacked model...** (it also asks for a factor if no row is selected). You choose the name and place; the colour
files (`.mtl`, textures) are copied along and the source file is never overwritten. The saved model is shown next to the original
(*Attacked*) and can be opened with **Extract message** to try it as the receiver.

Measured on a real car (332,922 vertices) with a 39-character message:
* **Fragile** message: 100 % with no change; fully readable only up to about x1.00000005 (five parts in 100 million); a few letters
  survive up to about x1.0000002; beyond that nothing, and even x1.01 leaves about 50 % of the bits (chance level).
* **Robust** message: 100 % of the carriers and the whole message at **every** factor from x0.5 to x2 (and x3), after rotation and after
  moving. It still fails for non-uniform stretching and reordered vertices; the report should say so.
## Rotation and translation attacks
**Simulate rotation attack** and **Simulate translation attack** work like the scaling test: choose any stego model, give its key, and run the standard set (rotation: X, Y, Z at 1, 15, 45, 90 and 180 degrees = 15 tests; translation: X, Y, Z at 1%, 10% and 100% of the model's bounding-box diagonal = 9 tests) or one test of your choice. Results go into the *Rotation and translation* tab, with the untouched model as the baseline row. *Save attacked model...* saves the selected row as a new .obj (only the `v` lines change, 6 decimals), and *Export CSV* saves the table. Rotation is about the coordinate origin. Automated tests: `tests/test_transform_attack.py`.

## Tests
* `python -m unittest discover -s tests -t . -v` - all automated checks.
* `python tests/run_experiments.py your_model.obj [--attack]` - message experiments (+ scaling table), writes `logs/experiment_results.csv`.
* `python -m unittest tests.test_robust -v` - the robust mode alone (resize, rotate, move, noise, wrong key, limits, duplicates, signature).
* `python tests/gui_audit.py 1200 720` - clicks-and-hit-tests every button, box and field of the main window and two dialogs; lists any that are disabled, covered, clipped or too small (needs a display).
* `python tests/run_detection_tests.py [your_model.obj] [--trials N]` - detection rate of the old method vs the current one (uses `tests/tamper_helpers.py`; the app itself has no tamper tool).

## Limitations
* `.obj` only. Text messages only. Colours are shown, but recolouring a model is not detected by the signature.
* Encrypted messages cannot be read partially after damage; plain messages can (characters are counted individually).
