"""
QuizPanel — QWidget for the Quiz tab.

Three sub-modes selectable by radio buttons:
  (A) Self-assessment  — click a cell to guess its CD; revealed when correct
  (B) Professor export — PDF quiz sheet (unlabelled grid) + answer key
  (C) Live class reveal— single-click reveals one cell at a time (projector mode)

The panel receives simulation data via set_render_data().
It renders the matrix WITHOUT process-window overlays or defect badges.
"""

from __future__ import annotations

import math
import csv
import datetime
import io
import tempfile
import os

import numpy as np
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QRadioButton, QButtonGroup, QFileDialog, QLineEdit,
    QSizePolicy, QInputDialog, QMessageBox, QGroupBox,
)
from PyQt6.QtCore import Qt

import matplotlib
matplotlib.use("QtAgg")
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from matplotlib.patches import FancyBboxPatch
from matplotlib import colors as mcolors

import resist_sim as sim

# headless for PDF
import matplotlib
_backend_saved = matplotlib.get_backend()


# ─────────────────────────────────────────────────────────────────────────────

class QuizPanel(QWidget):
    """
    Interactive quiz overlay for the exposure matrix.
    """

    MODE_SELF      = 0
    MODE_PROF_EXPORT = 1
    MODE_REVEAL    = 2

    def __init__(self, parent=None):
        super().__init__(parent)
        self._sp: dict            = {}
        self._resist_grids: dict  = {}   # {(ri,ci): np.ndarray}
        self._nom_resist: np.ndarray | None = None

        # Quiz state
        self._cd_nm_map: dict     = {}   # {(ri,ci): float}
        self._revealed: set       = set()
        self._guesses:  dict      = {}   # {(ri,ci): float}
        self._picked: tuple | None = None

        self._build_ui()

    # ── UI ────────────────────────────────────────────────────────────────────

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(6)

        # Mode selector
        mode_grp = QGroupBox("Quiz mode")
        mode_h   = QHBoxLayout(mode_grp)
        self._mode_grp = QButtonGroup(self)
        for idx, label in enumerate(["Self-assessment",
                                      "Professor export (PDF)",
                                      "Live class reveal"]):
            rb = QRadioButton(label)
            self._mode_grp.addButton(rb, idx)
            mode_h.addWidget(rb)
        self._mode_grp.button(0).setChecked(True)
        self._mode_grp.idClicked.connect(self._on_mode_changed)
        root.addWidget(mode_grp)

        # Action bar
        act_h = QHBoxLayout()
        self._reset_btn = QPushButton("Reset Quiz")
        self._reset_btn.setFixedHeight(26)
        self._reset_btn.clicked.connect(self._reset_quiz)
        act_h.addWidget(self._reset_btn)

        self._reveal_all_btn = QPushButton("Reveal All")
        self._reveal_all_btn.setFixedHeight(26)
        self._reveal_all_btn.clicked.connect(self._reveal_all)
        act_h.addWidget(self._reveal_all_btn)

        self._export_btn = QPushButton("Export Quiz PDF")
        self._export_btn.setFixedHeight(26)
        self._export_btn.clicked.connect(self._export_quiz_pdf)
        act_h.addWidget(self._export_btn)

        self._score_lbl = QLabel("")
        self._score_lbl.setStyleSheet("color:#AAAAAA; font-size:10px;")
        act_h.addStretch()
        act_h.addWidget(self._score_lbl)
        root.addLayout(act_h)

        # Guess bar (self-assessment mode)
        self._guess_bar = QWidget()
        guess_h = QHBoxLayout(self._guess_bar)
        guess_h.setContentsMargins(0, 0, 0, 0)
        guess_h.addWidget(QLabel("Your guess (nm):"))
        self._guess_input = QLineEdit()
        self._guess_input.setFixedWidth(90)
        self._guess_input.setPlaceholderText("e.g. 1200")
        self._guess_input.returnPressed.connect(self._submit_guess)
        guess_h.addWidget(self._guess_input)
        submit_btn = QPushButton("Submit")
        submit_btn.setFixedHeight(24)
        submit_btn.clicked.connect(self._submit_guess)
        guess_h.addWidget(submit_btn)
        self._feedback_lbl = QLabel("")
        self._feedback_lbl.setStyleSheet("font-weight:bold; font-size:11px;")
        guess_h.addWidget(self._feedback_lbl)
        guess_h.addStretch()
        root.addWidget(self._guess_bar)

        # Instruction label
        self._instr = QLabel("Load matrix first, then click a cell to quiz yourself.")
        self._instr.setStyleSheet("color:#888; font-size:10px;")
        root.addWidget(self._instr)

        # Figure canvas
        self._fig = Figure(facecolor="#0B0B0B")
        self._canvas = FigureCanvas(self._fig)
        self._canvas.setSizePolicy(QSizePolicy.Policy.Expanding,
                                    QSizePolicy.Policy.Expanding)
        self._canvas.mpl_connect("button_press_event", self._on_click)
        root.addWidget(self._canvas, 1)

        self._on_mode_changed(self.MODE_SELF)

    # ── External API ──────────────────────────────────────────────────────────

    def set_render_data(self, resist_grids: dict, nom_resist, sp: dict):
        """Called after main matrix render with resist arrays and sim params."""
        self._resist_grids = resist_grids
        self._nom_resist   = nom_resist
        self._sp           = sp
        cut_row            = sp.get("cut_row", sim.CELL_PX // 4)
        self._cd_nm_map    = {
            key: float(sim.compute_cd(r, cut_row) * sim.PIXEL_UM * 1000)
            for key, r in resist_grids.items()
        }
        if self.isVisible():
            self._draw()

    def showEvent(self, event):
        super().showEvent(event)
        if self._resist_grids:
            self._draw()

    # ── Internal ──────────────────────────────────────────────────────────────

    def _on_mode_changed(self, mode_id: int):
        is_self   = mode_id == self.MODE_SELF
        is_reveal = mode_id == self.MODE_REVEAL
        self._guess_bar.setVisible(is_self)
        self._reveal_all_btn.setVisible(is_self or is_reveal)
        self._export_btn.setVisible(mode_id == self.MODE_PROF_EXPORT)
        self._reset_quiz()

        if is_self:
            self._instr.setText(
                "Click any cell — enter your CD guess in nm, then hit Submit.")
        elif mode_id == self.MODE_PROF_EXPORT:
            self._instr.setText(
                "Click 'Export Quiz PDF' to generate quiz sheet + answer key.")
        else:
            self._instr.setText(
                "Click cells one-by-one to reveal during class.")

    def _reset_quiz(self):
        self._revealed.clear()
        self._guesses.clear()
        self._picked = None
        self._feedback_lbl.setText("")
        self._score_lbl.setText("")
        if self._guess_input.isVisible():
            self._guess_input.clear()
        self._draw()

    def _reveal_all(self):
        self._revealed = set(self._cd_nm_map.keys())
        self._update_score()
        self._draw()

    def _on_click(self, event):
        if event.inaxes is None or not self._cd_nm_map:
            return
        ax   = event.inaxes
        mode = self._mode_grp.checkedId()

        # Find which (ri,ci) was clicked from the axis tag
        key = getattr(ax, "_quiz_key", None)
        if key is None:
            return

        if mode == self.MODE_SELF:
            self._picked = key
            self._guess_input.setFocus()
            self._feedback_lbl.setText(
                f"Cell ({key[0]+1},{key[1]+1}) — enter your guess")
            self._draw()

        elif mode == self.MODE_REVEAL:
            self._revealed.add(key)
            self._update_score()
            self._draw()

    def _submit_guess(self):
        if self._picked is None:
            return
        text = self._guess_input.text().strip()
        try:
            guess = float(text)
        except ValueError:
            self._feedback_lbl.setText("Enter a number in nm.")
            return

        actual = self._cd_nm_map.get(self._picked)
        if actual is None:
            return
        self._guesses[self._picked] = guess
        self._revealed.add(self._picked)
        error_pct = abs(guess - actual) / actual * 100 if actual > 0 else 0

        if error_pct < 5:
            msg = f"✓ Correct!  ({actual:.0f} nm, error {error_pct:.1f}%)"
            color = "#22CC55"
        elif error_pct < 15:
            msg = f"◑ Close  ({actual:.0f} nm, error {error_pct:.1f}%)"
            color = "#FFCC00"
        else:
            msg = f"✗ Off  ({actual:.0f} nm, error {error_pct:.1f}%)"
            color = "#FF4444"

        self._feedback_lbl.setText(msg)
        self._feedback_lbl.setStyleSheet(
            f"font-weight:bold; font-size:11px; color:{color};")
        self._guess_input.clear()
        self._picked = None
        self._update_score()
        self._draw()

    def _update_score(self):
        if not self._guesses:
            self._score_lbl.setText("")
            return
        n      = len(self._guesses)
        n_ok   = sum(1 for k, g in self._guesses.items()
                     if abs(g - self._cd_nm_map.get(k, 0)) /
                        max(self._cd_nm_map.get(k, 1), 1) * 100 < 15)
        self._score_lbl.setText(f"Score: {n_ok}/{n} within 15%")

    def _draw(self):
        if not self._cd_nm_map:
            self._fig.clear()
            ax = self._fig.add_subplot(111)
            ax.set_facecolor("#0B0B0B")
            ax.text(0.5, 0.5, "No matrix loaded.\nRender a matrix first.",
                    ha="center", va="center", color="#555", fontsize=12,
                    transform=ax.transAxes)
            ax.set_xticks([]); ax.set_yticks([])
            self._canvas.draw_idle()
            return

        sp    = self._sp
        doses = sp.get("doses", [sp.get("nominal_dose", sim.DEFAULT_NOMINAL_DOSE)])
        devs  = sp.get("develops", [sp.get("nominal_develop", sim.DEFAULT_NOMINAL_DEV)])
        nr, nc = len(devs), len(doses)
        mode   = self._mode_grp.checkedId()

        self._fig.clear()
        self._fig.patch.set_facecolor("#0B0B0B")
        axes = self._fig.subplots(nr, nc, squeeze=False)

        for ri_plot in range(nr):
            ri_data = nr - 1 - ri_plot
            for ci in range(nc):
                ax    = axes[ri_plot][ci]
                ax._quiz_key = (ri_data, ci)
                key   = (ri_data, ci)
                resist = self._resist_grids.get(key)
                actual = self._cd_nm_map.get(key, 0)
                revealed = key in self._revealed
                picked   = key == self._picked

                if resist is not None:
                    ax.imshow(resist, cmap="gray", vmin=0, vmax=1,
                              origin="upper", aspect="equal",
                              interpolation="nearest")
                else:
                    ax.set_facecolor("#222")

                ax.set_xticks([]); ax.set_yticks([])
                for sp_ax in ax.spines.values():
                    sp_ax.set_edgecolor("#22CC55" if picked else "#333")
                    sp_ax.set_linewidth(2.5 if picked else 0.8)

                if revealed:
                    guess = self._guesses.get(key)
                    if guess is not None:
                        err = abs(guess - actual) / actual * 100 if actual > 0 else 0
                        clr = "#22CC55" if err < 5 else "#FFCC00" if err < 15 else "#FF4444"
                        label = f"{actual:.0f}\n(G:{guess:.0f})"
                    else:
                        clr   = "#F5C518"
                        label = f"{actual:.0f} nm"
                    ax.text(0.5, 0.5, label,
                            transform=ax.transAxes, ha="center", va="center",
                            fontsize=9, fontweight="bold", color=clr,
                            bbox=dict(facecolor="#000000AA", pad=2, boxstyle="round"))
                elif mode != self.MODE_PROF_EXPORT:
                    ax.text(0.5, 0.5, "?",
                            transform=ax.transAxes, ha="center", va="center",
                            fontsize=18, fontweight="bold", color="#444444",
                            bbox=dict(facecolor="#000000CC", pad=2, boxstyle="round"))

                # Always show dose/develop label at top of column / left of row
                if ri_plot == 0:
                    ax.set_title(f"{doses[ci]:.0f} mJ/cm²",
                                 fontsize=7, color="#AAAAAA", pad=2)
                if ci == 0:
                    ax.set_ylabel(f"{devs[ri_data]:.0f} s",
                                  fontsize=7, color="#AAAAAA", labelpad=2)

        self._fig.tight_layout(pad=0.4)
        self._canvas.draw_idle()

    # ── PDF export ────────────────────────────────────────────────────────────

    def _export_quiz_pdf(self):
        if not self._cd_nm_map:
            QMessageBox.warning(self, "No data", "Render a matrix first.")
            return

        course, ok = QInputDialog.getText(
            self, "Quiz export", "Course / section label (optional):")
        if not ok:
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "Save quiz PDF", "quiz_lithography.pdf",
            "PDF (*.pdf);;All (*)")
        if not path:
            return

        try:
            out = export_quiz_pdf(
                self._resist_grids, self._cd_nm_map, self._sp,
                course_label=course, out_path=path)
            QMessageBox.information(self, "Saved", f"Quiz PDF saved:\n{out}")
        except Exception as ex:
            QMessageBox.critical(self, "Error", str(ex))


# ─────────────────────────────────────────────────────────────────────────────
# Stand-alone functions (no Qt imports needed for batch/headless use)
# ─────────────────────────────────────────────────────────────────────────────

def export_quiz_pdf(resist_grids: dict,
                    cd_nm_map: dict,
                    sp: dict,
                    course_label: str = "",
                    out_path: str = "quiz_lithography.pdf") -> str:
    """
    Generate a 2-page PDF: quiz sheet (unlabelled) + answer key (fully labelled).
    Uses Agg backend to avoid Qt conflicts.
    """
    import matplotlib
    import matplotlib.pyplot as _plt
    from matplotlib.backends.backend_pdf import PdfPages

    doses = sp.get("doses", [sp.get("nominal_dose", sim.DEFAULT_NOMINAL_DOSE)])
    devs  = sp.get("develops", [sp.get("nominal_develop", sim.DEFAULT_NOMINAL_DEV)])
    nr, nc = len(devs), len(doses)

    with matplotlib.rc_context({"backend": "Agg"}):
        with PdfPages(out_path) as pdf:
            for page in ("quiz", "key"):
                fig, axes = plt.subplots(
                    nr, nc, figsize=(max(8, nc * 1.8), max(6, nr * 1.8)),
                    squeeze=False)
                fig.patch.set_facecolor("#0B0B0B")
                hdr = "AZ P4110 / AZ400K — Photolithography Quiz"
                if course_label:
                    hdr += f"  ·  {course_label}"
                if page == "key":
                    hdr += "  [ANSWER KEY]"
                fig.suptitle(hdr, color="white", fontsize=12, fontweight="bold")

                for ri_plot in range(nr):
                    ri_data = nr - 1 - ri_plot
                    for ci in range(nc):
                        ax  = axes[ri_plot][ci]
                        key = (ri_data, ci)
                        r   = resist_grids.get(key)
                        cd  = cd_nm_map.get(key, 0)

                        if r is not None:
                            ax.imshow(r, cmap="gray", vmin=0, vmax=1,
                                      origin="upper", aspect="equal",
                                      interpolation="nearest")
                        else:
                            ax.set_facecolor("#222")

                        ax.set_xticks([]); ax.set_yticks([])
                        for s in ax.spines.values():
                            s.set_edgecolor("#555")

                        if page == "key":
                            ax.text(0.5, 0.5, f"{cd:.0f} nm",
                                    transform=ax.transAxes,
                                    ha="center", va="center",
                                    fontsize=10, fontweight="bold", color="#F5C518",
                                    bbox=dict(facecolor="#000000BB", pad=3,
                                              boxstyle="round"))

                        if ri_plot == 0:
                            ax.set_title(f"{doses[ci]:.0f} mJ",
                                         fontsize=7, color="#AAAAAA", pad=2)
                        if ci == 0:
                            ax.set_ylabel(f"{devs[ri_data]:.0f} s",
                                          fontsize=7, color="#AAAAAA")

                if page == "quiz":
                    fig.text(0.5, 0.005,
                             "Name: ________________________________  "
                             "Date: ________________  "
                             "Score: ______",
                             ha="center", fontsize=9, color="#AAAAAA")

                fig.tight_layout(pad=0.5, rect=[0, 0.03, 1, 0.96])
                pdf.savefig(fig, facecolor=fig.get_facecolor())
                plt.close(fig)

            d = pdf.infodict()
            d["Title"]  = "Lithography Quiz"
            d["Author"] = "TCR Exposure Matrix Simulator"
            d["CreationDate"] = datetime.datetime.now()

    return out_path
