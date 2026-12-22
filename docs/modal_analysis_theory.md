# 固有値解析 理論マニュアル

Structural Toolbox の固有値解析（`stb modal`、GUI の「固有値…」）が、どの式をどの順に解いているかをまとめたものです。実装は `classes/modal.py` の `ModalSolve` にあり、本書の式番号と対応するコードの場所を各節に示します。

入力の書き方とオプションは `docs/input_format.md` の「Eigenvalue analysis」を参照してください。

---

## 1. 概要

非減衰の自由振動の固有値問題を解き、次のものを求めます。

- 固有円振動数 $\omega_i$、固有振動数 $f_i$、固有周期 $T_i$
- モード形 $\boldsymbol{\phi}_i$
- 刺激係数 $\beta_{i,d}$、有効質量比、その累積（方向 $d$ = X, Y, Z ごと）

剛性は静的解析と同じものを使います。質量は節点の並進自由度に集中させた集中質量です。

内部の単位は N、m、kg で、$\omega$ は rad/s になります。入力の kN と t は読み込み時に N と kg に直します。

---

## 2. 基礎方程式

節点変位ベクトルを $\mathbf{u}(t)$ とすると、非減衰の自由振動の運動方程式は

$$
\mathbf{M}\,\ddot{\mathbf{u}} + \mathbf{K}\,\mathbf{u} = \mathbf{0} \tag{1}
$$

です。$\mathbf{u}(t) = \boldsymbol{\phi}\,\sin(\omega t + \theta)$ と置くと、一般化固有値問題

$$
\mathbf{K}\,\boldsymbol{\phi} = \omega^{2}\,\mathbf{M}\,\boldsymbol{\phi} \tag{2}
$$

になります。$\mathbf{K}$ は剛性行列、$\mathbf{M}$ は質量行列です。固有円振動数 $\omega$ から

$$
f = \frac{\omega}{2\pi}, \qquad T = \frac{1}{f} = \frac{2\pi}{\omega} \tag{3}
$$

を求めます。

---

## 3. 剛性行列

### 3.1 全体剛性

1 節点あたり 6 自由度（並進 $u_x, u_y, u_z$、回転 $\theta_x, \theta_y, \theta_z$）で、節点数を $n$ とすると全体の自由度数は $6n$ です。全体剛性 $\mathbf{K}$ は静的解析と同じ `Solve.CreateGlobalStiffMX` で組み立てます。含まれるのは次の要素です。

- 梁要素（12 自由度。せん断変形と端部回転バネを含む。`docs/element_stiffness_matrix.md` を参照）
- 床の面内剛性を表す三角形膜要素（CST）
- 木造耐力壁のせん断パネル

幾何剛性（P-Δ 効果）は含みません。

### 3.2 多点拘束（剛床など）

剛床や床と部材の接合は、従属自由度を独立自由度の一次結合で表す多点拘束（MPC）で扱います。従属自由度を消去した独立自由度のベクトルを $\bar{\mathbf{u}}$ とすると

$$
\mathbf{u} = \mathbf{T}\,\bar{\mathbf{u}} \tag{4}
$$

と書けます。$\mathbf{T}$ は `Solve.BuildMPCTransformation` が作る変換行列です。これを式 (2) に代入して左から $\mathbf{T}^{\mathsf T}$ を掛けると、縮約した固有値問題

$$
\bar{\mathbf{K}}\,\bar{\boldsymbol{\phi}} = \omega^{2}\,\bar{\mathbf{M}}\,\bar{\boldsymbol{\phi}},
\qquad
\bar{\mathbf{K}} = \mathbf{T}^{\mathsf T}\mathbf{K}\,\mathbf{T},
\quad
\bar{\mathbf{M}} = \mathbf{T}^{\mathsf T}\mathbf{M}\,\mathbf{T} \tag{5}
$$

になります。MPC が無いモデルでは $\mathbf{T} = \mathbf{I}$ です。

### 3.3 支点

支点で拘束した自由度は、$\bar{\mathbf{K}}$ のその行と列を 0 にして他の自由度から切り離し、対角に正の値（自由な自由度の対角の最大値）を置きます（`Solve.ApplySupportConstraints`）。こうすると行列の大きさを変えずに $\bar{\mathbf{K}}$ が正則になります。

拘束した自由度には質量を載せません（4.4 節）。したがって、対角に置いた値は固有値に影響しません。

---

## 4. 質量行列

### 4.1 集中質量

節点 $j$ の質量を $m_j$ として、その節点の並進自由度の対角に $m_j$ を置いた対角行列を質量行列とします。

$$
\mathbf{M} = \operatorname{diag}\bigl(\dots,\ \underbrace{m_j,\ m_j,\ (m_j)}_{u_x,\,u_y,\,(u_z)},\ \underbrace{0,\ 0,\ 0}_{\theta_x,\,\theta_y,\,\theta_z},\ \dots\bigr) \tag{6}
$$

- 既定では水平 2 方向（X、Y）だけに載せます。建物の水平方向の周期を求めるためで、梁や床の上下振動のモードが混ざらないようにしています。
- `--vertical` を指定すると Z 方向にも同じ $m_j$ を載せます。
- 節点の回転慣性は 0 です。整合質量行列（consistent mass）は使いません。

### 4.2 節点質量の求め方

$m_j$ は次の 2 つの和です（`ModalSolve.NodalMasses`）。

$$
m_j = \max\!\Bigl(0,\ \sum_{c} \gamma_c\,\frac{-F^{(c)}_{z,j}}{g}\Bigr) + \sum_{k \in \text{NMAS}(j)} m^{\text{add}}_k \tag{7}
$$

**第 1 項（荷重ケースから）。** $F^{(c)}_{z,j}$ は荷重ケース $c$ の節点 $j$ の鉛直方向の等価節点荷重（上向きが正）、$\gamma_c$ は荷重ケースの係数、$g = 9.80665\ \mathrm{m/s^2}$ です。

- 等価節点荷重は静的解析の荷重ベクトルそのもの（`Solve.CreateLoadMx`、支点拘束を掛ける前）です。節点荷重（`PLOD`）、部材荷重（`ELOD`、`EPLD`）、面荷重（`ALOD`）、自重（`GLOD`）がすべて入ります。部材上の荷重は固定端力として両端の節点に振り分けられます。
- 既定の荷重ケースは地震用重量と同じ決め方です。モデルと同じ場所にプロジェクトファイル（`model.project.json`）があり、`load_conditions.seismic.weight_load_cases` が書かれていればその荷重ケースと係数を使います。無ければ `LNME` の TYPE 1（固定荷重）と TYPE 3（地震用積載荷重）を係数 1 で使います。`--mass-lc` で変更できます。
- 自重（`GLOD`）の荷重ケースが質量の荷重ケースに入っていないときは、警告を出します。自重のケースに `LNME` の TYPE 1 が付いていないと起こります。
- 合計が上向き（質量が負）になる節点は 0 とし、警告を出します。丸め誤差を拾わないよう、判定には許容値 $10^{-9}\times\max(|m|_{\max},\,1\ \mathrm{kg})$ を使います。
- 等価節点荷重のうちモーメント成分は使いません。

**第 2 項（節点質量レコード）。** `NMAS` レコードで節点に直接与えた質量です。同じ節点に複数あれば加算します。`NMAS` は固有値解析だけで使い、静的解析の荷重にはなりません。

### 4.3 剛床と回転慣性

節点には回転慣性を与えませんが、剛床の回転慣性は式 (5) の $\bar{\mathbf{M}} = \mathbf{T}^{\mathsf T}\mathbf{M}\,\mathbf{T}$ から自動的に出てきます。剛床では、床内の節点の水平変位が代表点の並進 $(U_x, U_y)$ と鉛直軸まわりの回転 $\Theta_z$ で

$$
u_{x,j} = U_x - (y_j - y_0)\,\Theta_z, \qquad u_{y,j} = U_y + (x_j - x_0)\,\Theta_z \tag{8}
$$

と表されるので、$\bar{\mathbf{M}}$ の $\Theta_z$ の対角には $\sum_j m_j\,r_j^{2}$（$r_j$ は代表点からの水平距離）が、並進と回転の連成項には質量の一次モーメントが入ります。重心と剛心のずれによるねじれ振動は、この項を通して解に現れます。

### 4.4 拘束した自由度の質量

支点で拘束した自由度の質量は取り除きます。その自由度は動かないので振動に関与しません。有効質量比の分母（7.2 節）にも入れません。

---

## 5. 解法

### 5.1 質量行列が特異であること

回転自由度と質量の無い節点があるので、$\bar{\mathbf{M}}$ は特異（半正定値）です。式 (5) を $\bar{\mathbf{M}}^{-1}$ を使う形や $\bar{\mathbf{M}}$ のコレスキー分解を使う形には直せません。一方、$\bar{\mathbf{K}}$ は安定な構造であれば正定値です。そこで $\bar{\mathbf{K}}^{-1}$ を使い、質量のある自由度だけの小さな標準固有値問題に直して解きます。

### 5.2 質量行列の分解

質量行列を平方根で分解します。質量のある並進自由度を列に並べ、その自由度の行に $\sqrt{m_j}$ を置いた行列を $\mathbf{S}$（$6n \times n_m$）とすると

$$
\mathbf{M} = \mathbf{S}\,\mathbf{S}^{\mathsf T} \tag{9}
$$

です。MPC 変換と支点の処理を掛けて

$$
\mathbf{L} = \mathbf{D}\,\mathbf{T}^{\mathsf T}\mathbf{S},
\qquad
\bar{\mathbf{M}} = \mathbf{L}\,\mathbf{L}^{\mathsf T} \tag{10}
$$

とします。$\mathbf{D}$ は拘束した自由度で 0、それ以外で 1 の対角行列です（4.4 節）。すべて 0 になった列（質量が支点の自由度だけに載っている列）は取り除き、残った列の数を $n_m$ とします。$n_m$ が質量自由度数で、求められるモードの数の上限です。

### 5.3 標準固有値問題への変換

式 (5) に式 (10) を代入すると

$$
\bar{\mathbf{K}}\,\bar{\boldsymbol{\phi}} = \omega^{2}\,\mathbf{L}\,\mathbf{L}^{\mathsf T}\bar{\boldsymbol{\phi}} \tag{11}
$$

です。ここで

$$
\mathbf{y} = \mathbf{L}^{\mathsf T}\bar{\boldsymbol{\phi}} \tag{12}
$$

と置き、式 (11) の左から $\mathbf{L}^{\mathsf T}\bar{\mathbf{K}}^{-1}$ を掛けると $\mathbf{y} = \omega^{2}\,\mathbf{L}^{\mathsf T}\bar{\mathbf{K}}^{-1}\mathbf{L}\,\mathbf{y}$ となるので、

$$
\mathbf{A}\,\mathbf{y} = \mu\,\mathbf{y},
\qquad
\mathbf{A} = \mathbf{L}^{\mathsf T}\bar{\mathbf{K}}^{-1}\mathbf{L},
\qquad
\mu = \frac{1}{\omega^{2}} \tag{13}
$$

という $n_m \times n_m$ の対称な標準固有値問題が得られます。$\mathbf{A}$ は半正定値で、固有値 $\mu$ の大きい順が周期の長い順です。

$$
\omega_i = \frac{1}{\sqrt{\mu_i}}, \qquad T_i = 2\pi\sqrt{\mu_i} \tag{14}
$$

モード形は式 (11) から

$$
\bar{\boldsymbol{\phi}}_i = \frac{1}{\mu_i}\,\bar{\mathbf{K}}^{-1}\mathbf{L}\,\mathbf{y}_i,
\qquad
\boldsymbol{\phi}_i = \mathbf{T}\,\bar{\boldsymbol{\phi}}_i \tag{15}
$$

で戻します。回転や質量の無い節点の成分も、この式で同時に求まります。$\mathbf{y}_i$ を単位長さにとると

$$
\bar{\boldsymbol{\phi}}_i^{\mathsf T}\,\bar{\mathbf{M}}\,\bar{\boldsymbol{\phi}}_i
= \mathbf{y}_i^{\mathsf T}\mathbf{y}_i = 1 \tag{16}
$$

となり、式 (15) のモード形は質量について正規化されています。

この変換は、質量の無い自由度を静的に縮約することと同じです。それらの自由度の質量は本当に 0 なので、近似（Guyan 縮約のような質量の切り捨て）は入りません。式 (5) の有限な固有値と式 (13) の正の固有値は一致します。

### 5.4 数値計算

$\bar{\mathbf{K}}^{-1}$ は陽には作らず、疎行列の LU 分解（SuperLU）を 1 回行って、右辺ごとに前進・後退代入します。列の並べ替えは、非零要素が 20 万を超えるとき `MMD_AT_PLUS_A`、それ以下は `COLAMD` です（静的解析と同じ）。

固有値問題 (13) の解き方は質量自由度数 $n_m$ で切り替えます（`ModalSolve.MassModes`）。

| 条件 | 方法 |
| --- | --- |
| $n_m \le 2000$、または求める次数 $N \ge n_m - 1$ | $\mathbf{A}$ を陽に作り（代入を $n_m$ 列ぶん）、$\tfrac12(\mathbf{A} + \mathbf{A}^{\mathsf T})$ で対称化して、密行列の対称固有値解法（LAPACK）で全固有値を求める |
| 上記以外 | $\mathbf{A}$ を作らず、$\mathbf{y} \mapsto \mathbf{L}^{\mathsf T}\bar{\mathbf{K}}^{-1}\mathbf{L}\,\mathbf{y}$ の演算だけを与えて、ARPACK（陰的リスタート付きランチョス法）で大きい方から $N$ 個を求める。収束判定の相対許容値は $10^{-10}$ |

求める固有値が $\mathbf{A}$ の最大側にあるので、ランチョス法ではシフトなしで低次モードから収束します。

### 5.5 モードの選別

固有値を大きい順に並べ、

$$
\mu_i > 10^{-12}\,\mu_1 \tag{17}
$$

を満たすものだけを振動モードとして残し、先頭から指定した次数 $N$ 個を出力します。式 (17) を満たさないものは数値的に 0 の固有値で、振動モードではありません。残ったモードが $N$ より少ないときは、その旨の警告を出します。

---

## 6. 安定性の確認

$\bar{\mathbf{K}}$ が特異、またはそれに近いと、質量を持つ不安定モード（機構）の周期は有限になりません。固有値問題を解く前に次の確認をします（`Solve.CheckStability` を流用）。

1. LU 分解が失敗したら「剛性行列が特異」としてエラーにします。
2. 各方向 $d$ の単位加速度による慣性力 $\mathbf{p}_d = \bar{\mathbf{M}}\,\mathbf{r}_d$（$\mathbf{r}_d$ は 7.1 節）を荷重とみなします。
3. $\bar{\mathbf{K}}$ の 1 ノルム条件数の推定値が $10^{10}$ 未満なら安定とします。
4. そうでなければ $\bar{\mathbf{K}}$ の低次の固有対 $(\lambda, \mathbf{v})$ を求め、$|\lambda| / \lambda_{\max} < 10^{-12}$ の弱いモードのうち、$|\mathbf{v}^{\mathsf T}\mathbf{p}_d| > 10^{-8}\,\lVert\mathbf{p}_d\rVert$ となるものがあればエラーにします。

慣性力が作用しない弱いモード（質量の無いピン節点の回転など）は、静的解析と同じく許容します。

このほか、質量が全く無いモデル、質量がすべて支点の自由度に載っているモデルもエラーにします。

---

## 7. 刺激係数と有効質量

### 7.1 刺激係数

方向 $d$ の単位並進を表すベクトル $\mathbf{r}_d$ を、全節点の $d$ 方向の並進自由度で 1、それ以外で 0 とします。$i$ 次モードの $d$ 方向の刺激係数は

$$
\beta_{i,d} = \frac{\boldsymbol{\phi}_i^{\mathsf T}\mathbf{M}\,\mathbf{r}_d}{\boldsymbol{\phi}_i^{\mathsf T}\mathbf{M}\,\boldsymbol{\phi}_i} \tag{18}
$$

です。プログラムでは縮約した量で計算します。質量正規化したモード（式 (16)）に対しては分母が 1 なので

$$
\hat\beta_{i,d} = \bar{\boldsymbol{\phi}}_i^{\mathsf T}\bar{\mathbf{M}}\,\bar{\mathbf{r}}_d = \mathbf{y}_i^{\mathsf T}\bigl(\mathbf{L}^{\mathsf T}\bar{\mathbf{r}}_d\bigr) \tag{19}
$$

です。$\bar{\mathbf{r}}_d$ は $\mathbf{r}_d$ から独立自由度の成分を取り出したものです。剛床の MPC では $\mathbf{T}\,\bar{\mathbf{r}}_d = \mathbf{r}_d$ が成り立ち、剛体並進がそのまま表せます。

### 7.2 有効質量と有効質量比

$d$ 方向の全質量（支点の自由度を除く）は

$$
M_d = \bar{\mathbf{r}}_d^{\mathsf T}\bar{\mathbf{M}}\,\bar{\mathbf{r}}_d = \lVert \mathbf{L}^{\mathsf T}\bar{\mathbf{r}}_d \rVert^{2} \tag{20}
$$

$i$ 次モードの有効質量と有効質量比は

$$
M^{*}_{i,d} = \frac{\bigl(\boldsymbol{\phi}_i^{\mathsf T}\mathbf{M}\,\mathbf{r}_d\bigr)^{2}}{\boldsymbol{\phi}_i^{\mathsf T}\mathbf{M}\,\boldsymbol{\phi}_i} = \hat\beta_{i,d}^{\,2},
\qquad
\rho_{i,d} = \frac{M^{*}_{i,d}}{M_d} \tag{21}
$$

です。有効質量はモード形の正規化の仕方によりません。

$\mathbf{y}_i$（$i = 1, \dots, n_m$）は $\mathbf{A}$ の固有ベクトルで正規直交基底をなすので、

$$
\sum_{i=1}^{n_m} \hat\beta_{i,d}^{\,2}
= \sum_{i=1}^{n_m} \bigl(\mathbf{y}_i^{\mathsf T}\mathbf{L}^{\mathsf T}\bar{\mathbf{r}}_d\bigr)^{2}
= \lVert \mathbf{L}^{\mathsf T}\bar{\mathbf{r}}_d \rVert^{2} = M_d \tag{22}
$$

となり、全モードの有効質量比の和は 1 です。出力する次数までの累積が 1 に届かないときは、残りが高次モードにあることを示します。

### 7.3 出力するモード形の正規化

出力するモード形は、並進成分のうち絶対値が最大のものが $+1$ になるように正規化します。質量正規化したモードの、その成分の値（符号付き）を $p_i$ とすると

$$
\boldsymbol{\phi}^{\text{out}}_i = \frac{\boldsymbol{\phi}_i}{p_i},
\qquad
\beta^{\text{out}}_{i,d} = \hat\beta_{i,d}\;p_i \tag{23}
$$

です。式 (18) からわかるとおり、モード形を $1/p_i$ 倍すると刺激係数は $p_i$ 倍になります。出力する刺激係数は、出力するモード形に対応する値です。積 $\beta_{i,d}\,\boldsymbol{\phi}_i$（刺激関数）は正規化によりません。

回転成分も同じ $1/p_i$ を掛けて出力するので、単位は「並進 1 m あたりの rad」です。

### 7.4 刺激係数と有効質量の物理的な意味

**刺激係数。** 一様な地動加速度 $\ddot{u}_g(t)$ が $d$ 方向に作用すると、運動方程式の右辺は $-\mathbf{M}\,\mathbf{r}_d\,\ddot{u}_g$ です。変位をモードの重ね合わせ $\mathbf{u} = \sum_i \boldsymbol{\phi}_i\,q_i(t)$ で表し、モードの直交性を使うと、各モードの座標 $q_i$ は

$$
\ddot{q}_i + \omega_i^{2}\,q_i = -\beta_{i,d}\,\ddot{u}_g \tag{24}
$$

に従います。つまり $\beta_{i,d}$ は、$i$ 次モードに入る地動の倍率です。また、質量のある自由度の上では

$$
\mathbf{r}_d = \sum_{i=1}^{n_m} \beta_{i,d}\,\boldsymbol{\phi}_i \tag{25}
$$

が成り立ちます。一様な並進 $\mathbf{r}_d$ を各モードに分解したときの係数が刺激係数です。

**有効質量。** 式 (24) から、$i$ 次モードは固有周期 $T_i$ の 1 質点系と同じ応答をします。その 1 質点系の応答加速度を $S_{a,i}$ とすると、$i$ 次モードが基礎に伝える $d$ 方向のせん断力（ベースシア）の最大値は

$$
V_{i,d} = \mathbf{r}_d^{\mathsf T}\mathbf{M}\,\boldsymbol{\phi}_i\;\beta_{i,d}\;S_{a,i} = M^{*}_{i,d}\,S_{a,i} \tag{26}
$$

です。ベースシアについて、$i$ 次モードは質量 $M^{*}_{i,d}$・周期 $T_i$ の 1 質点系と等価で、有効質量比 $\rho_{i,d}$ はそのモードが全質量のうちどれだけを受け持つかを表します。

9.2 節の例では、式 (25) は中間の質点で $1.284 \times 0.3246 + 0.5832 \times 1 = 1.000$、頂部で $1.284 \times 1 + 0.5832 \times (-0.4870) = 1.000$ となります。

---

## 8. 出力

結果は `mdl.modal`（`ModalResult`）に入り、テキスト（`.eig`）には次のレコードを書きます。

| レコード | 内容 | 対応する式 |
| --- | --- | --- |
| `MODE` | 次数、周期 $T$ (s)、振動数 $f$ (Hz)、$\omega$ (rad/s)、方向ごとの刺激係数 $\beta^{\text{out}}$、有効質量比 $\rho$、その累積 | (3)、(14)、(21)、(23) |
| `MASS` | 節点質量 $m_j$ (t) | (7) |
| `MSHP` | モード形 $\boldsymbol{\phi}^{\text{out}}$（節点ごとの 6 成分） | (15)、(23) |

---

## 9. 検証例

以下はテスト `tests/test_modal.py` に入っている例です。材料は $E = 205000\ \mathrm{N/mm^2}$、$G = 79000\ \mathrm{N/mm^2}$、断面は $200 \times 300$ mm の矩形（$A = 0.06\ \mathrm{m^2}$、$I = 2.0\times10^{-4}$ および $4.5\times10^{-4}\ \mathrm{m^4}$、せん断有効断面積 $A_s = 0.05\ \mathrm{m^2}$）です。

### 9.1 先端に質量のある片持ち梁

長さ $L = 2$ m の片持ち梁の先端に $m = 2$ t の節点質量（`NMAS`）を置き、3 方向に質量を載せます。梁の質量は無視しています。先端の剛性 $k$ から $\omega = \sqrt{k/m}$ です。

| モード | 剛性 $k$ | 理論値 $\omega$ (rad/s) | プログラム $\omega$ (rad/s) |
| --- | --- | --- | --- |
| 弱軸曲げ | $\bigl(\tfrac{L^3}{3EI} + \tfrac{L}{GA_s}\bigr)^{-1}$、$I = 2.0\times10^{-4}$ | 87.339 | 87.339 |
| 強軸曲げ | 同上、$I = 4.5\times10^{-4}$ | 130.381 | 130.381 |
| 軸方向 | $EA/L$ | 1753.568 | 1753.568 |

梁要素はせん断変形を含むので、曲げの剛性にはせん断の項 $L/(GA_s)$ が入ります。せん断変形を無視した値（$k = 3EI/L^3$）は弱軸で 87.679 rad/s で、差は 0.4% です。各モードの有効質量比は、それぞれの方向で 1.000 になります。

### 9.2 2 質点の柱

高さ 6 m の片持ち柱の中間（3 m）に 3 t、頂部（6 m）に 2 t を置きます。弱軸方向（X）の結果は次のとおりです。

| 次数（X 方向） | $T$ (s) | モード形（中間, 頂部） | $\beta$ | 有効質量比 |
| --- | --- | --- | --- | --- |
| 1 | 0.26674 | (0.3246, 1) | 1.2840 | 0.7637 |
| 2 | 0.04731 | (1, −0.4870) | 0.5832 | 0.2363 |

1 次モードについて式 (18) を手で確かめると

$$
\beta = \frac{3 \times 0.3246 + 2 \times 1}{3 \times 0.3246^{2} + 2 \times 1^{2}} = \frac{2.9738}{2.3161} = 1.284
$$

$$
\rho = \frac{2.9738^{2} / 2.3161}{3 + 2} = 0.7637
$$

で、プログラムの値と一致します。有効質量比の和は $0.7637 + 0.2363 = 1.0000$ です（式 (22)）。テストでは、静的解析で求めた 2 × 2 のたわみ性行列から別に解いた固有値・モード形・刺激係数とも照合しています。

### 9.3 サンプルモデルでの残差

剛床の無い骨組と剛床のある 3 階建てのサンプルについて、テスト内で $\bar{\mathbf{K}}$ と $\bar{\mathbf{M}}$ を組み直し、求めた各モードが

$$
\lVert \bar{\mathbf{K}}\bar{\boldsymbol{\phi}}_i - \omega_i^{2}\,\bar{\mathbf{M}}\bar{\boldsymbol{\phi}}_i \rVert < 10^{-6}\,\lVert \omega_i^{2}\,\bar{\mathbf{M}}\bar{\boldsymbol{\phi}}_i \rVert
$$

を満たすことを確認しています。密行列の解法と ARPACK の解法が同じ結果になることも確認しています。

---

## 10. 前提と適用範囲

- **線形・非減衰。** 減衰は考えません。部材や接合部の非線形、浮き上がりも考えません。
- **集中質量。** 質量は節点の並進だけに置きます。部材の分布質量は両端の節点に振り分けられるので、部材 1 本の中で起きる振動（梁単体の曲げ振動など）は、中間に節点を設けないと表せません。
- **回転慣性。** 節点の回転慣性は 0 です。剛床の鉛直軸まわりの回転慣性だけは、床内の節点質量の配置から自動的に入ります（4.3 節）。床の質量が少数の節点に集まっているモデルでは、ねじれモードの周期に影響します。
- **質量の出どころ。** 荷重から作る質量は鉛直荷重だけを見ます。水平荷重や、床に水平力として与えた地震荷重（`DLOD`）は質量になりません。
- **幾何剛性。** 軸力による剛性の変化（P-Δ）は含みません。
- **設計用周期との関係。** 地震力の計算（$R_t$、$A_i$ 分布）に使う設計用一次固有周期は、入力値または略算式 $T = (0.02 + 0.01\alpha)h$ のままで、本解析の結果は自動では使われません。
- **応答計算。** 応答スペクトル法や時刻歴応答解析は行いません。出力する刺激係数と有効質量比は、それらを別途行うための量です。

---

## 11. 記号

| 記号 | 意味 |
| --- | --- |
| $\mathbf{K}$, $\bar{\mathbf{K}}$ | 全体剛性行列、MPC と支点を処理したあとの剛性行列 |
| $\mathbf{M}$, $\bar{\mathbf{M}}$ | 質量行列、同上 |
| $\mathbf{T}$ | MPC の変換行列（式 (4)） |
| $\mathbf{D}$ | 拘束した自由度で 0、それ以外で 1 の対角行列 |
| $\mathbf{S}$, $\mathbf{L}$ | 質量行列の平方根による分解（式 (9)、(10)） |
| $\mathbf{A}$ | 質量自由度の標準固有値問題の行列（式 (13)） |
| $\mu$ | $\mathbf{A}$ の固有値、$\mu = 1/\omega^2$ |
| $\omega$, $f$, $T$ | 固有円振動数 (rad/s)、固有振動数 (Hz)、固有周期 (s) |
| $\boldsymbol{\phi}$, $\bar{\boldsymbol{\phi}}$, $\mathbf{y}$ | モード形（全自由度、独立自由度、質量自由度の座標） |
| $m_j$ | 節点 $j$ の質量 |
| $n$, $n_m$, $N$ | 節点数、質量自由度数、求める次数 |
| $\mathbf{r}_d$ | $d$ 方向の単位並進ベクトル |
| $\beta_{i,d}$, $\hat\beta_{i,d}$ | 刺激係数（出力の正規化、質量正規化） |
| $M_d$, $M^{*}_{i,d}$, $\rho_{i,d}$ | 全質量、有効質量、有効質量比 |
| $g$ | 重力加速度 $9.80665\ \mathrm{m/s^2}$ |
| $\gamma_c$ | 質量にする荷重ケース $c$ の係数 |
