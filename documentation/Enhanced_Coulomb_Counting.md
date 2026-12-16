# Enhanced Coulomb Counting (ECC) - Pseudocode

Algorithm as implemented in `src/bms/coulomb_counting.cpp`.

**Changes 2026-12-16 (Q-17 decided, BMS-DEC-011):** regions are decided by the measured OCV SOC
instead of the counted SOC (BUG-07, BUG-40); the low anchor stores `soc_ocv`; the offset `b` is
also corrected outside the low region when OCV and count disagree by more than 5 %; the capacity
is updated once per cycle with `alpha_C = 0.25` (BUG-24); `b_frac = 1.5` and
`b_step_max_frac = 0.01` (the earlier values 0.10 / 0.001 do not fit the rebase scheme: after a
store `b = -C * SOC`, so |b| <= 0.1 C would cap the SOC at 10 %). OCV valid after 60 s with
|I| < 10 A (BMS-DEC-010) and only with settled cell voltages; right after start-up a settled
voltage counts after 30 s (BMS-DEC-014). The first version of this pseudocode (state decisions and low anchor
on `soc_cc`, EMA every second) is in git history.

```text
# Called every 1s (Task1000ms)
# Model: q = b + C * SOC
# SOH = C / C_rated

# --- Parameters / Thresholds ---
float soc_low_set   = 0.20
float soc_high_set  = 0.80
float soc_hyst      = 0.05

float soc_low_reset   = soc_low_set  + soc_hyst   # 0.25
float soc_high_reset  = soc_high_set - soc_hyst   # 0.75

float gamma_b = 0.05     # offset learning gain
float alpha_C = 0.25     # capacity EMA gain, applied once per cycle
float soc_mid_tol  = 0.05   # start b correction outside the low region
float soc_mid_done = 0.005  # stop it again

# --- Rated capacity (constant / calibration) ---
float C_rated_as          # rated capacity [As]

# --- Bounds (tune to your system) ---
float C_min = 0.50 * C_rated_as
float C_max = 1.20 * C_rated_as

float b_frac = 1.50                 # |b| <= b_frac * C (after a store b = -C*SOC, so >= 1 needed)
float b_step_max_frac = 0.01        # max |Δb| per second as fraction of C

# --- Persistent (NVM) ---
# Values in q-frame are stored rebased against current q_as
float b_as_nvm                # stored offset term [As], rebased
float C_as                    # slope/capacity [As]
float soh                      # SOH = C_as / C_rated_as
bool  have_low_anchor
float q_low_as_nvm            # stored low anchor charge [As], rebased
float soc_low_anchor           # measured SOC (soc_ocv) at the low anchor
bool  was_above_high_set       # persistent cycle-state flag

# --- Runtime (RAM) ---
float q_as                     # integrated charge [As] (from shunt)
float b_as                     # runtime offset: q at SOC=0 [As]
float q_low_as                 # runtime low anchor charge [As]
bool  ocv_valid                # |I| < 10 A for >= 60 s (>= 30 s in the start-up rest) and the
                               # cell voltages settled: mean of the newest 5 vs. the oldest 5
                               # samples of a 30 s window differ by <= 2 mV (lowest and highest cell)
bool  mid_correction_active    # b correction outside the low region running
float soc_ocv                  # OCV -> SOC (0..1)
float soc_cc                   # SOC from CC using b_as, C_as

function clamp(x, lo, hi):
    if x < lo: return lo
    if x > hi: return hi
    return x

function LoadPersistent():
    # Load all NVM fields first (b_as_nvm, q_low_as_nvm, C_as, soh, flags...)
    # Convert rebased NVM values back into current q_as frame.
    # If q_as is reset to 0 at boot, runtime values equal NVM values directly.
    b_as     = b_as_nvm     + q_as
    q_low_as = q_low_as_nvm + q_as

function StorePersistent():
    # Rebase q-referenced values to make them invariant to q_as reset on reboot
    b_as_nvm     = b_as     - q_as
    q_low_as_nvm = q_low_as - q_as
    # Store all NVM fields (b_as_nvm, q_low_as_nvm, C_as, soh, flags...)

function Task1000ms():

    # ============================================================
    # RESET LOW ANCHOR when coming from high_set and going below high_reset
    # ============================================================
    if was_above_high_set and (soc_cc <= soc_high_reset):
        have_low_anchor    = false
        was_above_high_set = false

    # ============================================================
    # Track that we reached high region at least once (persistent)
    # ============================================================
    if soc_cc >= soc_high_set:
        was_above_high_set = true

    low_region  = ocv_valid and (soc_ocv <= soc_low_set)
    high_region = ocv_valid and (soc_ocv >= soc_high_set)

    # ============================================================
    # 1) OFFSET b: always in the low region, elsewhere only on a clear deviation
    # ============================================================
    if not ocv_valid:
        mid_correction_active = false
    elif not low_region:
        dev = abs(soc_ocv - soc_cc)
        if dev > soc_mid_tol:  mid_correction_active = true
        elif dev < soc_mid_done: mid_correction_active = false

    if low_region or mid_correction_active:
        e = q_as - (b_as + C_as * soc_ocv)
        delta_b = clamp(gamma_b * e, -b_step_max_frac * C_as, +b_step_max_frac * C_as)
        b_as = clamp(b_as + delta_b, -b_frac * C_as, +b_frac * C_as)
        soc_cc = clamp((q_as - b_as) / C_as, 0, 1)

    if low_region:
        have_low_anchor = true
        q_low_as        = q_as
        soc_low_anchor  = soc_ocv

    # ============================================================
    # 2) HIGH REGION: capacity update once per cycle + SOH update
    # ============================================================
    if high_region and have_low_anchor and (soc_ocv > soc_low_anchor):
        C_new = (q_as - q_low_as) / (soc_ocv - soc_low_anchor)
        C_new = clamp(C_new, 0.30 * C_rated_as, 1.50 * C_rated_as)
        C_as  = clamp((1 - alpha_C) * C_as + alpha_C * C_new, C_min, C_max)
        soh   = clamp(C_as / C_rated_as, 0.0, 1.5)
        have_low_anchor = false     # next update needs a new low anchor (once per cycle)

```

## State of the art (web research, 2026-12-16)

Short literature check of the algorithm above (re-review of BMS-DEC-010/-011). Sources are
papers, patents and open-source BMS documentation; no OEM production data was found.

| Topic | Literature | This BMS | Assessment |
|---|---|---|---|
| SOC method | Coulomb counting with OCV correction after rest is the common industrial baseline; foxBMS offers coulomb counting, Libre Solar uses coulomb counting with table calibration. Model-based filters (EKF) are the more advanced option and also correct under load, but need a cell model with parameters over temperature and ageing. | Coulomb counting + OCV correction (offset `b`) | Matches the baseline; below EKF level. |
| Rest time for a valid OCV | No common value; NMC needs about 1–3 h for a near-equilibrium OCV; a dV/dt criterion is recommended instead of a fixed time. Hysteresis shifts the OCV with charge/discharge history. | 60 s with \|I\| < 10 A plus a dV/dt check (≤ 2 mV per 30 s); after start-up a settled voltage counts after 30 s (BMS-DEC-010, -014); damped by the 5 % gate and γ = 0.05 | dV/dt as recommended; still no hysteresis model. Low-current AC charging (< 10 A) counts as rest when the voltage is steady (owner decision: kept). |
| Capacity / SOH | Two rest points plus the charge counted between them is a published method (patent US 10371753); the time between the two points should be limited to limit current-offset drift. | Low anchor ≤ 20 %, high anchor ≥ 80 %, once per cycle, α = 0.25 (BMS-DEC-011) | Matches; anchor age deliberately not limited (owner decision, Q-35). |
| OCV table | The OCV–SOC relation changes with temperature and ageing; a fixed table becomes less accurate over life. | Fixed table, temperature-dependent (BUG-02 fixed) | Ageing not modelled. |

Sources:
- foxBMS state estimation: https://iisb-foxbms.iisb.fraunhofer.de/foxbms/docs/latest/software/modules/application/algorithm/state-estimation/state-estimation.html
- Libre Solar BMS firmware: https://libresolar.github.io/software/bms.html
- Review of SOC estimation for EVs (Electronics 2022): https://doi.org/10.3390/electronics11111795
- TU Delft thesis, SOC correction strategies: https://repository.tudelft.nl/file/File_8d128c2b-8045-44fd-9f4b-19b8ca61a41d
- OCV detection and rest time (Batteries 2026): https://www.mdpi.com/2313-0105/12/1/32
- OCV hysteresis, Stanford: https://pangea.stanford.edu/ERE/pdf/OnoriPDF/Journals/103.pdf
- Relax, estimate, and track (arXiv 2408.01127): https://arxiv.org/html/2408.01127v2
- Patent US 10371753, online capacity/SOH from rest points: https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/10371753
- Patent US 10670662, calibration of coulomb counting: https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/10670662
