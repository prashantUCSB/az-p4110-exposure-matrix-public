"""
ExperimentTab — QWidget for the Experiment tab.

Three-phase workflow:
  Phase 1: Select goal → generate protocol → export CSV
  Phase 2: Enter measured CD values in the table
  Phase 3: Fit model, view comparison plot, apply params to main window
"""

from __future__ import annotations

import csv
import math
import numpy as np

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox,
    QLabel, QPushButton, QComboBox, QSpinBox, QTableWidget,
    QTableWidgetItem, QFileDialog, QSizePolicy, QSplitter,
    QTextEdit, QHeaderView, QAbstractItemView,
)
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont

import matplotlib
matplotlib.use("QtAgg")
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure

from experiment_engine import ExperimentEngine, GOALS, FIT_METHODS
import resist_sim as sim


# Column indices
COL_DOSE    = 0
COL_DEV     = 1
COL_PURPOSE = 2
COL_PRED    = 3
COL_MEAS    = 4
HEADERS     = ["Dose\n(mJ/cm²)", "Develop\n(s)", "Purpose",
               "Predicted\nCD (nm)", "Measured\nCD (nm)"]


class ExperimentTab(QWidget):
    """
    Full experiment workflow widget.
    Emits params_fitted(e_th, gamma) when the user clicks Apply.
    """

    params_fitted = pyqtSignal(float, float)  # (e_th, gamma)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._engine = ExperimentEngine()
        self._sim_params: dict = {}
        self._build_ui()

    # ── UI construction ───────────────────────────────────────────────────────

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        splitter = QSplitter(Qt.Orientation.Vertical)
        root.addWidget(splitter)

        # ── Phase 1: Protocol generator ───────────────────────────────────────
        p1 = QGroupBox("1 · Design Experiment")
        p1_lay = QVBoxLayout(p1)
        p1_lay.setContentsMargins(8, 6, 8, 8)
        p1_lay.setSpacing(6)

        p1_form = QFormLayout()
        p1_form.setLabelAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        p1_form.setHorizontalSpacing(8)

        self._goal_combo = QComboBox()
        self._goal_combo.addItems(GOALS)
        p1_form.addRow("Goal:", self._goal_combo)

        self._nmin_spin = QSpinBox()
        self._nmin_spin.setRange(2, 20)
        self._nmin_spin.setValue(ExperimentEngine.N_MIN_DEFAULT)
        self._nmin_spin.setToolTip("Minimum measurements to trigger automatic model revision")
        self._nmin_spin.setFixedWidth(60)
        self._nmin_spin.valueChanged.connect(
            lambda v: setattr(self._engine, "n_min_for_fit", v))
        p1_form.addRow("Min pts for fit:", self._nmin_spin)
        p1_lay.addLayout(p1_form)

        btn_row1 = QHBoxLayout()
        gen_btn = QPushButton("Generate Protocol")
        gen_btn.setFixedHeight(28)
        gen_btn.clicked.connect(self._on_generate)
        btn_row1.addWidget(gen_btn)
        csv_btn = QPushButton("Export Protocol CSV")
        csv_btn.setFixedHeight(28)
        csv_btn.clicked.connect(self._export_csv)
        btn_row1.addWidget(csv_btn)
        btn_row1.addStretch()
        p1_lay.addLayout(btn_row1)

        # ── Phase 2: Data table ───────────────────────────────────────────────
        p2 = QGroupBox("2 · Enter Measurements")
        p2_lay = QVBoxLayout(p2)
        p2_lay.setContentsMargins(8, 6, 8, 8)
        p2_lay.setSpacing(4)

        self._table = QTableWidget(0, len(HEADERS))
        self._table.setHorizontalHeaderLabels(HEADERS)
        self._table.horizontalHeader().setSectionResizeMode(
            COL_PURPOSE, QHeaderView.ResizeMode.Stretch)
        for c in (COL_DOSE, COL_DEV, COL_PRED):
            self._table.horizontalHeader().setSectionResizeMode(
                c, QHeaderView.ResizeMode.ResizeToContents)
        self._table.horizontalHeader().setSectionResizeMode(
            COL_MEAS, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(COL_MEAS, 110)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers)
        self._table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setAlternatingRowColors(True)
        self._table.cellChanged.connect(self._on_cell_changed)
        self._table.setMinimumHeight(140)
        p2_lay.addWidget(self._table)

        btn_row2 = QHBoxLayout()
        clear_btn = QPushButton("Clear All Measurements")
        clear_btn.setFixedHeight(26)
        clear_btn.clicked.connect(self._clear_measurements)
        btn_row2.addWidget(clear_btn)
        self._n_meas_lbl = QLabel("0 measurements")
        self._n_meas_lbl.setStyleSheet("color:#888; font-size:10px;")
        btn_row2.addStretch()
        btn_row2.addWidget(self._n_meas_lbl)
        p2_lay.addLayout(btn_row2)

        # ── Phase 3: Comparison + revision ────────────────────────────────────
        p3 = QGroupBox("3 · Model Comparison & Revision")
        p3_lay = QVBoxLayout(p3)
        p3_lay.setContentsMargins(8, 6, 8, 8)
        p3_lay.setSpacing(6)

        fit_row = QHBoxLayout()
        self._method_combo = QComboBox()
        self._method_combo.addItems(FIT_METHODS)
        self._method_combo.setMinimumWidth(240)
        fit_row.addWidget(QLabel("Fit:"))
        fit_row.addWidget(self._method_combo, 1)
        fit_btn = QPushButton("Fit Model")
        fit_btn.setFixedHeight(28)
        fit_btn.clicked.connect(self._on_fit)
        fit_row.addWidget(fit_btn)
        self._apply_btn = QPushButton("Apply Fitted Params →")
        self._apply_btn.setFixedHeight(28)
        self._apply_btn.setEnabled(False)
        self._apply_btn.setToolTip(
            "Update E_th and γ spinboxes in the main window with fitted values")
        self._apply_btn.clicked.connect(self._on_apply)
        fit_row.addWidget(self._apply_btn)
        p3_lay.addLayout(fit_row)

        # Comparison figure
        self._fig = Figure(facecolor="#111111", figsize=(5, 3))
        self._canvas = FigureCanvas(self._fig)
        self._canvas.setSizePolicy(QSizePolicy.Policy.Expanding,
                                   QSizePolicy.Policy.Expanding)
        self._canvas.setMinimumHeight(160)
        p3_lay.addWidget(self._canvas, 1)

        # Diagnosis text
        self._diag_text = QTextEdit()
        self._diag_text.setReadOnly(True)
        self._diag_text.setFont(QFont("Courier New", 10))
        self._diag_text.setStyleSheet(
            "background:#111; color:#CCCCCC; border:1px solid #333;")
        self._diag_text.setFixedHeight(130)
        p3_lay.addWidget(self._diag_text)

        # Add all phases to splitter
        splitter.addWidget(p1)
        splitter.addWidget(p2)
        splitter.addWidget(p3)
        splitter.setSizes([120, 180, 320])

    # ── External API ──────────────────────────────────────────────────────────

    def set_sim_params(self, sp: dict):
        """Called after each main matrix render — updates predicted CDs."""
        self._sim_params = sp
        self._engine.set_sim_params(sp)
        self._refresh_predicted_column()
        self._update_diagnosis()

    def on_show(self, sp: dict):
        """Called when this tab becomes visible."""
        self.set_sim_params(sp)

    # ── Slots ─────────────────────────────────────────────────────────────────

    def _on_generate(self):
        goal = self._goal_combo.currentText()
        self._engine.suggest_protocol(goal)
        self._populate_table()
        self._refresh_comparison_plot()
        self._update_diagnosis()

    def _populate_table(self):
        self._table.blockSignals(True)
        self._table.setRowCount(0)
        for ri, rec in enumerate(self._engine.protocol):
            self._table.insertRow(ri)

            def _ro(text, align=Qt.AlignmentFlag.AlignCenter):
                it = QTableWidgetItem(str(text))
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                it.setTextAlignment(align)
                return it

            self._table.setItem(ri, COL_DOSE,    _ro(f"{rec.dose:.0f}"))
            self._table.setItem(ri, COL_DEV,     _ro(f"{rec.develop:.0f}"))
            self._table.setItem(ri, COL_PURPOSE,
                                _ro(rec.purpose, Qt.AlignmentFlag.AlignLeft |
                                    Qt.AlignmentFlag.AlignVCenter))
            pred_str = f"{rec.predicted_cd_nm:.0f}" if rec.predicted_cd_nm else "—"
            self._table.setItem(ri, COL_PRED, _ro(pred_str))

            meas_it = QTableWidgetItem(
                f"{rec.measured_cd_nm:.0f}" if rec.measured_cd_nm else "")
            meas_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            meas_it.setForeground(QColor("#66FF88"))
            meas_it.setToolTip(
                "Enter measured CD in nm.  Leave blank if not measured.")
            self._table.setItem(ri, COL_MEAS, meas_it)
        self._table.blockSignals(False)
        self._update_meas_label()

    def _refresh_predicted_column(self):
        self._table.blockSignals(True)
        for ri, rec in enumerate(self._engine.protocol):
            it = self._table.item(ri, COL_PRED)
            if it is not None:
                val = f"{rec.predicted_cd_nm:.0f}" if rec.predicted_cd_nm else "—"
                it.setText(val)
        self._table.blockSignals(False)

    def _on_cell_changed(self, row: int, col: int):
        if col != COL_MEAS:
            return
        it = self._table.item(row, col)
        text = it.text().strip() if it else ""
        try:
            cd_nm = float(text)
            self._engine.set_measurement(row, cd_nm)
        except ValueError:
            self._engine.set_measurement(row, -1)

        n = len(self._engine.measured_records())
        if n >= self._engine.n_min_for_fit:
            # Auto-fit when threshold reached
            method = self._method_combo.currentText()
            self._run_fit(method)
        self._refresh_comparison_plot()
        self._update_diagnosis()
        self._update_meas_label()

    def _on_fit(self):
        method = self._method_combo.currentText()
        self._run_fit(method)
        self._refresh_comparison_plot()
        self._update_diagnosis()

    def _run_fit(self, method: str):
        result = self._engine.fit(method)
        has_params = (result.get("converged") and
                      "e_th" in result and "gamma" in result)
        self._apply_btn.setEnabled(has_params)
        return result

    def _on_apply(self):
        fp = self._engine.fitted_params
        e_th  = fp.get("e_th")
        gamma = fp.get("gamma")
        if e_th and gamma:
            self.params_fitted.emit(float(e_th), float(gamma))

    def _clear_measurements(self):
        self._engine.clear_measurements()
        self._table.blockSignals(True)
        for ri in range(self._table.rowCount()):
            it = self._table.item(ri, COL_MEAS)
            if it:
                it.setText("")
        self._table.blockSignals(False)
        self._apply_btn.setEnabled(False)
        self._refresh_comparison_plot()
        self._update_diagnosis()
        self._update_meas_label()

    def _export_csv(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export protocol as CSV", "experiment_protocol.csv",
            "CSV (*.csv);;All (*)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["Dose (mJ/cm2)", "Develop (s)", "Purpose",
                        "Predicted CD (nm)", "Measured CD (nm)"])
            for rec in self._engine.protocol:
                w.writerow([rec.dose, rec.develop, rec.purpose,
                            f"{rec.predicted_cd_nm:.0f}" if rec.predicted_cd_nm else "",
                            f"{rec.measured_cd_nm:.0f}" if rec.measured_cd_nm else ""])

    def _update_meas_label(self):
        n = len(self._engine.measured_records())
        tot = len(self._engine.protocol)
        self._n_meas_lbl.setText(f"{n} / {tot} measured")

    # ── Comparison plot ───────────────────────────────────────────────────────

    def _refresh_comparison_plot(self):
        measured = self._engine.measured_records()
        self._fig.clear()
        self._fig.patch.set_facecolor("#111111")
        ax = self._fig.add_subplot(111)
        ax.set_facecolor("#1A1A1A")

        if not measured:
            ax.text(0.5, 0.5, "Enter measured CDs above\nto see comparison",
                    ha="center", va="center", color="#666", fontsize=11,
                    transform=ax.transAxes)
            ax.set_xticks([]); ax.set_yticks([])
            self._canvas.draw_idle()
            return

        preds = np.array([r.predicted_cd_nm or 0 for r in measured])
        meas  = np.array([r.measured_cd_nm        for r in measured])
        resid = meas - preds
        doses = np.array([r.dose for r in measured])

        fp = self._engine.fitted_params
        if fp.get("converged") and "e_th" in fp:
            fp_preds = np.array([
                self._engine._predict_cd_nm(
                    r.dose, r.develop,
                    override={"e_th": fp["e_th"],
                              "resist_sharpness": fp["gamma"]})
                for r in measured])
            ax.plot(doses, fp_preds, "g--", lw=1.5, alpha=0.8,
                    label="Fitted model")

        lim = max(np.max(np.abs(resid)) * 1.3, 50)
        ax.axhline(0, color="#555", lw=1.2, ls="--")
        ax.axhline( 100, color="#FF8800", lw=0.8, ls=":", alpha=0.6)
        ax.axhline(-100, color="#FF8800", lw=0.8, ls=":", alpha=0.6)

        colors = ["#FF4444" if abs(r) > 100 else "#66FF88" for r in resid]
        ax.scatter(doses, resid, c=colors, s=60, zorder=5)
        ax.plot(doses, resid, color="#888888", lw=0.8, alpha=0.5)

        for dose_v, r_v in zip(doses, resid):
            ax.annotate(f"{r_v:+.0f}", (dose_v, r_v),
                        textcoords="offset points", xytext=(3, 4),
                        fontsize=8, color="#CCCCCC")

        ax.set_xlabel("Dose (mJ/cm²)", color="#AAAAAA", fontsize=10)
        ax.set_ylabel("Measured − Predicted CD (nm)", color="#AAAAAA", fontsize=10)
        ax.tick_params(colors="#AAAAAA", labelsize=9)
        ax.set_ylim(-lim, lim)
        ax.set_title("Residuals: measured − original-model prediction",
                     color="#CCCCCC", fontsize=10, pad=4)
        ax.grid(color="#2A2A2A", lw=0.5)
        for sp in ax.spines.values():
            sp.set_edgecolor("#444")

        self._fig.tight_layout(pad=0.8)
        self._canvas.draw_idle()

    def _update_diagnosis(self):
        self._diag_text.setPlainText(self._engine.diagnose())
