# Initial - v1.0

The app will open a gui window with an a4 page. the user can then select the type of element they want to add to the page - from a sidebar with options.
e.g. the user may select node with options for shape (`circle`,  `triangle`, `rectangle`), size, fill colour, line colour, line thickness.
They can then drag and drop this element where they want on the page. left clicking on the element will bring up these options too (e.g. `shape`, `fill colour`, `line colour`, `line thickness`) as well as add text: (`font`, `text size`, `text colour` ). when the user selects an element they can also resize it, holding shift preserves aspect ratio. user can add arrows by selecting the arrow element from the sidebar. arrows can be drawn arbitrarily on the page and snap to other elements. holding shift prevents snapping. right clicking on the arrow also shows the dropdown menu of styling options. once an arrow is connected to an element, moving that element will bring the arrow with it. arrows can be curved in the dropdown styling menu, adding a quadratic bezier curve. text labels can be added to arrows. the text on arrows has dropdown options for alignment (aligned with arrow, aligned vertically / horzontally). selecting an element and pressing delete, deletes the element; `ctrl + c` copies the element; `ctrl + v` pastes the element at the cursor. the user can then press a compile tikz button that converts the tikz drawing on the page into tikz code.  

# v1.0 -> v1.1

## add snapping for elements

- snap align to horizontal / vertical centre
- snap align to 1/3, 1/4 of page horizontal / vertical
- snap align to other elements
- distribute evenly
## Maths support
- add latex maths symbol support
## Text alignment
currently, text cannot be aligned within a node. When a triangle node is created, text is too high and overlaps the line of the node.
- adjust alignment of text within an element
## Triangle nodes
- make equilateral by default
## Rescale window
- allow zooming in and out with `ctrl + scroll`
## Select elements
- select multiple elements by dragging a rectangle over region
- select multiple elements by `ctrl + lmb`
- deselect elements with `ctrl + lmb`
## Flow chart specifics
- add diamond decision nodes
- add elbow connectors
## Markov chain specifics
- add self loop option to arrow when attached to node
# v1.1 -> v1.2

- a drawing tool should stay selected, not reset to select each time
- by default, put cursor in text when a node is created
- add ctrl + backspace and ctrl + delete deleting whole words in text.
- add toolbar for
	- file: `open`, `save`
	- Markov chain when a user is creating a MC:
		- arrows between nodes automatically curve at global absolute value
		- adjustable & toggleable
		- when nodes are placed check aligned nodes for arrows entering them
		- if an arrow enters, show an arrow with same properties and text but all at 50% opacity
- remove undo redo as they follow standard hotkey
- when alt is held, user can click drag to move around page
## Changes

- **Node** and **Arrow** stay active after drawing. Placing a node focuses its Text field, so you can type a label and immediately click to place the next node. `Ctrl+Backspace` and `Ctrl+Delete` delete a word backwards or forwards.
- **File** contains **Open** and **Save**. **Undo** and **redo** use `Ctrl+Z`and `Ctrl+Y`. `Alt+left-drag` **pans the page** with any drawing tool active.
- **Markov chain mode** gives new arrows between distinct nodes a **shared curve magnitude**, initially 15 mm. You can adjust it or switch automatic curvature off.
- Placing a node in Markov chain mode checks the nearest aligned node in each direction for incoming arrows. Matching arrows appear as 50% opacity previews with the same styling and label. Click a preview to accept it or press Esc to dismiss it. Only accepted arrows are saved and exported.
# v1.2 -> v1.3
- toolbar -> `anchors` -> change number of anchors
- self loops should be able to be rotated around the node at these anchors, maintaining their curve from the object
- use select tool when `ctrl` is held in node or arrow mode
## Changes
- **Anchors** in the toolbar lets you choose any count from 4 to 16. The setting is saved with the diagram. Existing arrows keep their attachment positions when the count changes.
- **Self-loops** now have a square handle at the midpoint of the curve. Select the loop and drag that handle towards an anchor to rotate it while preserving its outward curve depth.
- Hold `Ctrl` in **Node** or **Arrow** mode to **select and drag objects** or **box-select a group**. Release `Ctrl` to resume drawing with the same tool.
# v1.3 -> v1.4
- user should be able to `tab` through properties.
- toolbar add `help` -> `keymap` -> list of all **keymaps and editing keymaps** / hotkeys
- add more font options
- don't add node when dragging, only clicking
## Changes

- `Tab` moves to the next property and `Shift+Tab` moves back. Both wrap around the panel, including Apply properties.
- **Help → Keymap** lists the editor **shortcuts** and mouse modifiers. Select an action, choose `Change shortcut`, press the new combination, then choose **Save**. Changes persist after restarting.
- Added Times, Palatino, Bookman, Century Schoolbook, Helvetica and Courier to the font menu and TikZ export.
- **Node** now creates a node on mouse release after a click. Moving four pixels or more cancels placement, even if you drag back to where you started.
# v1.4 -> v1.5
- `Ctrl+C` / `Ctrl+V` now **copies and pastes diagram elements** even immediately after placing a node. Highlighted label text still copies as text. If the pointer is outside the page, the duplicate appears slightly offset from the original.
- `Apply properties` now makes the **selected object’s styling and text the default for new objects of the same type** during the session. **Nodes** and ordinary **arrows** remember their defaults separately.
- **Markov-chain arrows** retain their existing **curvature** and suggestion behaviour. Editing one leaves your ordinary-arrow defaults intact.
# v1.6 -> v1.7
### Quick fixes
- `rmb` on page in `select` mode should show:
	- `paste`
	- `add element`
- `rmb` on node should have `copy styling` and `paste styling` options
	- does not change `text`
- latex rendering clips textbox - enlarge texbox veritcally for latex rendering mode
- `ctrl + a` selects all elements
- when multiple elements selected, allow user to resize selection
### Toolbar
- add `file` -> `new`
- add `view` -> `margins`
	- set page margins
	- green lines show margins on page
- add `view` -> `exceed margine` - toggle (default : false)
	- allow user to place / move elements that exceed margins
- add `view` -> `canvas`
    - set page size
- add `view` -> `page anchors`
    - adjust number of horizontal and vertical page anchors for snapping
### Anchors
- `anchors` should change the number of anchors per side of a node
#### Global options in toolbar
- `corners` - toggle
	- anchors at each corner of triangle
	- anchors at top/bottom/left/right of circle
	- anchors at each corner of rectangle
- `edges` - toggle
	- anchors at midpoint of each side of triangle
	- anchors at midpoint between 'corners' of circle - 'corners' as defined before
	- anchors at midpoint of each side of rectangle
- `# edges` should show the number of anchors on each edge with `+` or `-` options to increase or decrease anchor count
- anchors distributed evenly across length of each side
- triangles currently have an issue where they are not spread equally along a side - the angled sides concentrate their apex
#### Node specific anchors
- `rmb` on node should have `anchors` option to change anchor count - priority over global
### Alignment
- aligned nodes should snap to equal spacing between nodes
### Properties
- when tabbing through properties, should select all text in field
- when a node is selected, default select entire text field
- add `\n` for newline in text mode
### Arrows
- allow user to drag text anchor along arrows
- allow user to shift text relative to anchor on arrows - i.e. (above / below / left / right) of anchor
- allow custom arrow creation with mutliple elbows
	- `custom` arrows are drawn from anchor_out -> anchor_in then elbow points are added by `rmb` -> `add elbow`. then user can drag elbow points
## Changes
- **Page controls**. **File → New starts a diagram**. **View** lets you set the canvas size, four independent **margins**, and horizontal and vertical **snap counts**. Margins start at 10 mm and appear in green. **Exceed margins** starts off. Changing the margins leaves existing elements in place.
- **Node anchors and spacing**. **Anchors controls corners, edges and the number of anchors per edge**. Triangle anchors are evenly spaced along each side. `Right-click` a node to override its count. Aligned nodes now snap to equal gaps.
- **Selection and styling**. `Ctrl+A` on the canvas **selects all elements**. Drag a blue corner handle to **resize a group** while keeping **fonts and stroke widths fixed**. `Right-click` empty page space in `Select` mode for **Paste** or **Add element**. `Right-click` a node for **Copy styling** or **Paste styling**; its label is preserved.
- **Text**. Clicking a node selects its label text for replacement. Tabbing into a property selects the field contents. Type `\n` in plain-text mode for a line break. LaTeX previews now use a vertically padded image.
- **Arrows**. Connect the endpoints, `right-click` the arrow and choose **Add elbow** for each bend, then drag the **elbow handles**. On a selected labelled arrow, drag the yellow handle to slide the label anchor along the path. Drag the text itself to offset it, or use Label position for above, below, left or right.

# v1.7 → v1.8

- Added immediate dragging and resizing with Node or Arrow active, a left tool rail, and a right properties inspector.
- Added separate dark workspace and dark page preview controls.

# v1.8 → v1.9

- Added project-specific named node styles, linked editing and detachment.
- Added a live transition matrix with state reordering, exact numeric row totals, unresolved labels, and cell-to-arrow selection.
- Added configurable 1 mm and 5 mm nudge shortcuts and six node alignment commands.
- Added five-second recovery snapshots for saved and untitled diagrams, with separate drafts for concurrent editor sessions.

# v1.9 → v1.10

- Added optional figure export with reference label, plain-text or LaTeX caption, placement and centring. Copy and save use the live preview.

# v1.10 → v1.11

- Added cross-project reuse of named node styles and an arrow style menu for selected and new arrows.
- Added LaTeX transition matrix export. Copy the matrix or save it as a .tex file in the displayed state order.

# v1.11 → v1.12

- Restored toolbar menu and drawing tool operation.
- Moved Text and the LaTeX maths checkbox to the top of the properties inspector. New nodes and arrows start in maths mode.
- Grouped node properties under Shape and Design, and arrow properties under Connector, Label and Line. Direct connectors expose the curve setting.

# v1.12 → v1.13

- Fixed overlapping inspector sections. Expanding a section pushes the following controls down.
- Pinned Apply properties to the bottom of the sidebar. The mouse wheel scrolls overflowing fields without a visible scrollbar.
- Added shortcut hints to the drawing tools, Apply properties and supported dialog buttons. Hints use familiar key names such as Enter and Ctrl.
