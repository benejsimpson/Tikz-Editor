# Diagram Studio · TikZ

Diagram Studio is a Python desktop editor for drawing node-and-arrow diagrams and Markov chains. Place nodes, connect them with arrows, and edit labels directly on the canvas. Save your diagram as a JSON project to edit later, or export it as TikZ for use in LaTeX or Overleaf.

## Getting started

Use **Python 3.9 or newer** with Tkinter. On Windows, open a terminal in the folder containing `tikz_editor_v1.7.py` and run:

```
py tikz_editor_v1.7.py
```

The core editor uses the Python standard library. To preview LaTeX maths inside the editor, install the optional rendering packages:

```
py -m pip install matplotlib pillow numpy
```

If the editor window does not open, run `py -m tkinter` to check that Tkinter is installed. On systems that use the `python3` launcher, replace `py` with `python3`.

## Draw a two-state Markov chain

1. Enable **Markov chain → Markov chain mode**.
2. Choose **Node**, click the page and type `A`. Click a second spot and type `B`. The Node tool stays active, and each new node’s **Text** field receives focus automatically.
3. Choose **Arrow**. Drag from the right edge of A to the left edge of B. Drag back from B to A to add the reverse transition. With **Automatically curve new transitions** enabled, the two directions bend to opposite sides.
4. Hold **Ctrl** to select an arrow while the Arrow tool is active. Enter its transition probability in **Text**. For a fraction, choose **LaTeX maths**, enter `\frac{1}{2}` and click **Apply properties**.
5. Right-click A and choose **Add self-loop**. Select the loop and drag its square rotation handle towards the desired node anchor.
6. Choose **File → Save** to save the editable diagram, or **Compile TikZ → Copy TikZ** to copy the LaTeX source.

When you extend a row or column of states, the editor checks neighbouring states for incoming arrows. Suggested transitions appear faded and inherit the earlier arrow’s styling and label. Click a suggestion to accept it or press **Esc** to dismiss it. Only accepted transitions are saved and exported.

## Editing diagrams

|Task|How|
|---|---|
|Place a node|Choose **Node** and click the page. Dragging cancels placement.|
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
