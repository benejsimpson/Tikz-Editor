# Diagram Studio · TikZ

Diagram Studio is a Python desktop editor for drawing node-and-arrow diagrams and Markov chains. Place nodes, connect them with arrows, and edit labels directly on the canvas. Save your diagram as a JSON project to edit later, or export it as TikZ for use in LaTeX or Overleaf.

Version **1.13** · [Release history](changes.md)

## Getting started

Use **Python 3.9 or newer** with Tkinter. On Windows, open a terminal in the folder containing `tikz_editor.py` and run:

```
py tikz_editor.py
```

The core editor uses the Python standard library. To preview LaTeX maths inside the editor, install the optional rendering packages:

```
py -m pip install matplotlib pillow numpy
```

If the editor window does not open, run `py -m tkinter` to check that Tkinter is installed. On systems that use the `python3` launcher, replace `py` with `python3`.

## Workspace and appearance

Choose a drawing tool on the left and edit properties in the inspector on the right. After placing an element, drag its body or one of its handles with the drawing tool still active. Dragging a free arrow moves its endpoints. Attached endpoints follow their nodes. Under **View**, toggle **Dark workspace** and **Dark page preview** independently. Both preferences persist. Export uses the original diagram colours.

## Editing properties

Select a node or arrow to edit its **Text** at the top of the inspector. New elements start with **LaTeX maths** enabled. Clear the checkbox for plain text.

| Element | Inspector controls |
| --- | --- |
| Node | Expand **Shape** for the shape, width and height. Under **Design**, expand **Shape** for fill, outline and stroke width, or **Text** for font, size, colour and alignment. |
| Arrow | Expand **Connector** to set the route. **Direct** also exposes **Curve (mm)**. Open **Label** for text angle, font, size and colour, or **Line** for colour and stroke width. |

Opening a section moves the controls below it down. If the controls extend beyond the panel, scroll with the mouse wheel over the inspector. **Apply properties** stays at the bottom. Click it or press **Enter** with a property focused. Hover over the button or a drawing tool to see its current shortcut.

## Named node styles

Select a node, then choose **Styles → Create from selected node…** and name it. Select other nodes and choose that name under **Styles** to link them. Change a linked node’s shape, fill, stroke, font, font size or text colour and click **Apply properties** to update every member. Labels, dimensions and positions belong to each individual node. **Styles → Detach selected nodes** keeps their current appearance and lets you edit them independently. Named styles are saved in the project. To reuse a recent style in another diagram, right-click a node and choose **Styles → Apply style**. Use **Styles → Arrow style** to set the style for selected arrows and new arrows.

## Transition matrix

Open **Markov chain → Transition matrix…**. Each row is a source state and each column is a destination. Click a cell to highlight its arrows on the canvas. Select a row and use **Move state up/down** to reorder both axes. The project remembers the order. Self-loops occupy the diagonal, and parallel transition probabilities are added.

Use decimals, integer fractions, percentages or LaTeX fractions such as `\frac{1}{4}` for exact row totals. Symbolic and blank labels produce an unresolved total. A row with an out-of-range numeric probability is flagged. An absent transition contributes zero. The footer counts arrows without two attached endpoints.

Choose **Export transition matrix** to copy the matrix as LaTeX or save it as a .tex file. The export uses the displayed state order and exact numeric fractions. Include `\usepackage{amsmath}` in the destination document.

## Precision layout

Focus the canvas and use the arrow keys to move the selection by 1 mm. Hold **Shift** for 5 mm. These shortcuts can be changed in **Help → Keymap**. Select two or more nodes to align their left, centre or right positions, or their top, middle or bottom positions, using the inspector. The outer edges of the selected nodes determine the alignment target.

## Export as a LaTeX figure

Open **Compile TikZ** and tick **Make figure** to wrap the current drawing in a LaTeX figure. The optional figure name becomes a reference label: `discount model` becomes `fig:discount-model`. Set a caption, placement and centring, then copy or save the preview. Captions are plain text by default. Tick **LaTeX caption** to enter maths or commands directly. Choosing `H` placement requires the `float` package. A named figure without a caption still receives a figure number for references.

## Recovery

Every five seconds the editor checks for unsaved changes, including in untitled diagrams. A drag is captured after it finishes. If the app closes unexpectedly, the next launch offers to restore the last snapshot. Choose **Yes** to restore, **No** to discard, or **Cancel** to decide on a later launch. Save a restored diagram through **File → Save**. Each running window has its own recovery draft.

## Draw a two-state Markov chain

1. Enable **Markov chain → Markov chain mode**.
2. Choose **Node**, click the page and type `A`. Click a second spot and type `B`. The Node tool stays active, and each new node’s **Text** field receives focus automatically.
3. Choose **Arrow**. Drag from the right edge of A to the left edge of B. Start just inside B, clear of the selected endpoint handle, and drag back to A to add the reverse transition. With **Automatically curve new transitions** enabled, the two directions bend to opposite sides.
4. Hold **Ctrl** to select an arrow while the Arrow tool is active. Enter its transition probability in **Text**. For a fraction, choose **LaTeX maths**, enter `\frac{1}{2}` and click **Apply properties**.
5. Right-click A and choose **Add self-loop**. Select the loop and drag its square rotation handle towards the desired node anchor.
6. Choose **File → Save** to save the editable diagram, or **Compile TikZ → Copy TikZ** to copy the LaTeX source.

When you extend a row or column of states, the editor checks neighbouring states for incoming arrows. Suggested transitions appear faded and inherit the earlier arrow’s styling and label. Click a suggestion to accept it or press **Esc** to dismiss it. Only accepted transitions are saved and exported.

## Editing diagrams

|Task|How|
|---|---|
|Place a node|Choose **Node** and click the page. Dragging empty space cancels placement.|
|Select and move elements|Choose **Select**, then click an element or drag a box around several. Ctrl-click toggles individual elements in the selection.|
|Resize a group|Drag a blue corner handle. Node dimensions and spacing scale together while font sizes and stroke widths stay fixed. Hold **Shift** to resize proportionally.|
|Edit a label|Click a node to select its label text. In **Plain text** mode, type `\n` for a line break. **Tab** moves to the next property and selects its contents.|
|Reuse properties|Click **Apply properties** to use the current styling and text for subsequent nodes or ordinary arrows of the same type. Markov-chain transitions follow their own settings.|
|Copy styling only|Right-click the source node and choose **Copy styling**. Right-click the destination node and choose **Paste styling**. Its label is preserved.|
|Paste at a chosen position|In Select mode, right-click empty page space and choose **Paste**. The same menu offers **Add element → Node** or **Arrow**.|

## Arrows and labels

- **Connections.** Drag between node anchors to create an attached arrow. Its endpoints follow the nodes when you move them. Hold **Shift** while drawing for a free endpoint.
- **Custom elbows.** Draw the connection first. Right-click the arrow where you want a bend and choose **Add elbow**. Drag its handle into position and repeat for additional bends.
- **Label position.** Select a labelled arrow. Drag the **yellow handle** to move the label’s anchor along the path. Drag the **text itself** to offset it from that anchor. For a preset offset, right-click the arrow and choose **Label position → Above, Below, Left** or **Right**.

_This is not my own work. All code was produced by GPT-6.2 Astra (Medium). All I did was test and prompt._
