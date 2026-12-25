# 剛性マトリックス 理論マニュアル

Structural Toolbox の線材（梁・柱・ブレース、`ELEM`）が、どの式で剛性マトリックスを作っているかをまとめたものです。実装は `classes/elm.py`（要素剛性と座標変換）、`classes/sec.py`（断面の性質）、`classes/solve.py`（全体剛性、支点、部材端力）にあります。

## 1. 概要

- 線材は、両端に節点を持つ 2 節点の梁要素です。節点の自由度は 6（並進 3、回転 3）で、要素の剛性マトリックスは 12 × 12 です。
- 軸、ねじり、2 方向の曲げを、互いに独立な 4 つの部分として組み立てます。
- 曲げには、せん断変形を含めます（Timoshenko 梁）。
- 材端には、回転ばね（半剛接合、ピン）と軸ばねを付けられます（`EJNT`）。ばねは要素の中に取り込み、節点の自由度は増やしません。
- 要素ごとの局所座標で剛性を作り、座標変換して全体剛性に足し込みます。
- 線形弾性、微小変形です。剛域、そり、変断面は扱いません（10 章）。
- 内部の単位は N、m です。入力の mm、N/mm²、kNm/rad、kN/mm は、読み込み時に換算します。

シェル要素の剛性は「シェル要素 理論マニュアル」、非線形ばねの接線剛性は「荷重増分解析 理論マニュアル」にあります。

## 2. 自由度と局所座標

### 2.1 自由度の並び

要素の変位ベクトルは、i 端の 6 成分、j 端の 6 成分の順に並べます。番号は 0 から数えます。

| 番号 | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 成分 | $u_{xi}$ | $u_{yi}$ | $u_{zi}$ | $\theta_{xi}$ | $\theta_{yi}$ | $\theta_{zi}$ | $u_{xj}$ | $u_{yj}$ | $u_{zj}$ | $\theta_{xj}$ | $\theta_{yj}$ | $\theta_{zj}$ |

回転は、それぞれの軸まわりの右ねじの向きを正とします。4 つの部分が使う自由度は次のとおりです。

| 部分 | 使う自由度 | 剛性を決める量 |
| --- | --- | --- |
| 軸 | 0, 6 | $EA$ |
| ねじり | 3, 9 | $GJ$ |
| $z$ 軸まわりの曲げ（$xy$ 面内のたわみ） | 1, 5, 7, 11 | $EI_z$、$GA_{sy}$ |
| $y$ 軸まわりの曲げ（$xz$ 面内のたわみ） | 2, 4, 8, 10 | $EI_y$、$GA_{sz}$ |

### 2.2 局所座標

局所座標 $x, y, z$ は次のように決めます（図 1）。

- $x$：i 端から j 端へ向かう材軸。
- $y$：全体座標の $Z$ 軸と $x$ の外積 $Z \times x$ の向き。水平面内にあります。
- $z$：$x \times y$。材軸に直交し、上を向く側です。
- 部材の回転角 `Beta`（β）を与えると、$y$ と $z$ を $x$ まわりに β だけ回します。

鉛直な部材では $Z \times x$ が決まらないので、別の規則を使います。β = 0 のとき、$z$ は全体座標の $X$ の向きです。$y$ は、上向きの部材（i 端が下）で $-Y$、下向きの部材で $+Y$ になります。

断面の寸法との対応は、長方形断面（幅 B、せい H）の場合、せい H が局所 $z$ の向き、幅 B が局所 $y$ の向きです。水平な梁は β = 0 で「せいが鉛直」、鉛直な柱は β = 0 で「せいが全体 X の向き」になります。

<figure>
<svg viewBox="0 0 560 220" width="520" role="img" aria-label="線材の局所座標">
  <line x1="90" y1="160" x2="400" y2="110" stroke="#4b5d70" stroke-width="5"/>
  <circle cx="90" cy="160" r="5" fill="#333"/><circle cx="400" cy="110" r="5" fill="#333"/>
  <text x="66" y="182" font-size="13">i 端</text><text x="404" y="130" font-size="13">j 端</text>
  <line x1="245" y1="135" x2="335" y2="120.5" stroke="#c0392b" stroke-width="2.2"/>
  <polygon points="335,120.5 323,117 325,128" fill="#c0392b"/>
  <text x="300" y="150" font-size="14" fill="#c0392b">x（材軸）</text>
  <line x1="245" y1="135" x2="300" y2="88" stroke="#2e8b57" stroke-width="2.2"/>
  <polygon points="300,88 288,92 295,100" fill="#2e8b57"/>
  <text x="306" y="86" font-size="14" fill="#2e8b57">y（水平、奥の向き）</text>
  <line x1="245" y1="135" x2="233" y2="52" stroke="#1f6fb5" stroke-width="2.2"/>
  <polygon points="233,52 230,65 240,63" fill="#1f6fb5"/>
  <text x="242" y="52" font-size="14" fill="#1f6fb5">z（上の側）</text>
  <line x1="470" y1="190" x2="470" y2="130" stroke="#777" stroke-width="1.4"/>
  <polygon points="470,130 466,140 474,140" fill="#777"/>
  <text x="476" y="134" font-size="12" fill="#555">Z（全体）</text>
  <line x1="470" y1="190" x2="525" y2="190" stroke="#777" stroke-width="1.4"/>
  <polygon points="525,190 515,186 515,194" fill="#777"/>
  <text x="508" y="208" font-size="12" fill="#555">X</text>
  <line x1="470" y1="190" x2="505" y2="160" stroke="#777" stroke-width="1.4"/>
  <polygon points="505,160 495,163 500,170" fill="#777"/>
  <text x="510" y="160" font-size="12" fill="#555">Y</text>
</svg>
<figcaption>図 1　線材の局所座標（β = 0、鉛直でない部材）</figcaption>
</figure>

## 3. 断面の性質

剛性に使う断面の量は、断面積 $A$、断面二次モーメント $I_y, I_z$、ねじり定数 $J$、せん断に有効な断面積 $A_{sy}, A_{sz}$ です。断面の形（`SECT` の TYPE）ごとに、寸法から計算します。

$I_y$ は局所 $y$ 軸まわり、$I_z$ は局所 $z$ 軸まわりです。長方形では

$$
I_y = \frac{B H^3}{12}, \qquad I_z = \frac{H B^3}{12}
$$

です。せん断に有効な断面積は、次のように決めています。

| TYPE | 形 | $A_{sy}$ | $A_{sz}$ |
| --- | --- | --- | --- |
| 0 | 長方形 | $A / 1.2$ | $A / 1.2$ |
| 1 | 円 | $A / (10/9)$ | $A / (10/9)$ |
| 2 | I 形 | フランジ 2 枚の面積 | ウェブの面積 |
| 3 | 円形鋼管 | $A / 2$ | $A / 2$ |
| 4 | 角形鋼管 | フランジ 2 枚の面積 | ウェブ 2 枚の面積 |

$J$ はサン・ブナンのねじり定数です。長方形は級数の式、I 形は板要素の $bt^3/3$ の和、角形鋼管は閉断面の式で求めます。

## 4. 剛接の要素剛性

材端にばねが無い（両端とも剛接の）要素の剛性です。

### 4.1 軸とねじり

$$
\mathbf{k}_{\text{軸}} = \frac{EA}{L}
\begin{bmatrix} 1 & -1 \\ -1 & 1 \end{bmatrix},
\qquad
\mathbf{k}_{\text{ねじり}} = \frac{GJ}{L}
\begin{bmatrix} 1 & -1 \\ -1 & 1 \end{bmatrix}
\tag{1}
$$

$L$ は部材長（節点間の距離）です。

### 4.2 曲げ（せん断変形を含む）

せん断変形の大きさは、無次元の係数 $\Phi$ で表します。

$$
\Phi_y = \frac{12 E I_z}{G A_{sy} L^2}, \qquad
\Phi_z = \frac{12 E I_y}{G A_{sz} L^2}
\tag{2}
$$

$\Phi_y$ は $z$ 軸まわりの曲げ（$y$ 方向のせん断）、$\Phi_z$ は $y$ 軸まわりの曲げ（$z$ 方向のせん断）に使います。細長い部材では $\Phi$ は 0 に近づき、せん断変形を無視した梁（Bernoulli–Euler 梁）と同じになります。

$z$ 軸まわりの曲げの剛性は、変位を $(u_{yi}, \theta_{zi}, u_{yj}, \theta_{zj})$ の順に並べて

$$
\mathbf{k}_{z} = \frac{E I_z}{L^3 (1 + \Phi_y)}
\begin{bmatrix}
12 & 6L & -12 & 6L \\[4pt]
6L & (4 + \Phi_y) L^2 & -6L & (2 - \Phi_y) L^2 \\[4pt]
-12 & -6L & 12 & -6L \\[4pt]
6L & (2 - \Phi_y) L^2 & -6L & (4 + \Phi_y) L^2
\end{bmatrix}
\tag{3}
$$

です。$y$ 軸まわりの曲げは、変位を $(u_{zi}, \theta_{yi}, u_{zj}, \theta_{yj})$ の順に並べ、$I_z \to I_y$、$\Phi_y \to \Phi_z$ と置き換えたうえで、並進と回転を結ぶ項（$6L$ の項）の符号を逆にします。

$$
\mathbf{k}_{y} = \frac{E I_y}{L^3 (1 + \Phi_z)}
\begin{bmatrix}
12 & -6L & -12 & -6L \\[4pt]
-6L & (4 + \Phi_z) L^2 & 6L & (2 - \Phi_z) L^2 \\[4pt]
-12 & 6L & 12 & 6L \\[4pt]
-6L & (2 - \Phi_z) L^2 & 6L & (4 + \Phi_z) L^2
\end{bmatrix}
\tag{4}
$$

符号が変わるのは、回転の正の向きを右ねじで決めているためです。$\theta_z$ が正のとき材は $+y$ 側へ傾きますが、$\theta_y$ が正のとき材は $-z$ 側へ傾きます。

### 4.3 12 × 12 の形

式 (1)、(3)、(4) を 2.1 節の番号の位置に置くと、要素剛性は 6 × 6 の 4 つの部分に分けて書けます。

$$
\mathbf{k} =
\begin{bmatrix}
\mathbf{k}_{ii} & \mathbf{k}_{ij} \\
\mathbf{k}_{ij}^{\mathsf T} & \mathbf{k}_{jj}
\end{bmatrix}
\tag{5}
$$

記号を

$$
a = \frac{EA}{L},\quad t = \frac{GJ}{L},\quad
A_z = \frac{12 E I_z}{L^3 (1+\Phi_y)},\quad
B_z = \frac{6 E I_z}{L^2 (1+\Phi_y)},\quad
C_z = \frac{(4+\Phi_y) E I_z}{L (1+\Phi_y)},\quad
D_z = \frac{(2-\Phi_y) E I_z}{L (1+\Phi_y)}
$$

とし、$A_y, B_y, C_y, D_y$ は $I_y$ と $\Phi_z$ で同じ形に決めると、

$$
\mathbf{k}_{ii} =
\begin{bmatrix}
a & 0 & 0 & 0 & 0 & 0 \\
0 & A_z & 0 & 0 & 0 & B_z \\
0 & 0 & A_y & 0 & -B_y & 0 \\
0 & 0 & 0 & t & 0 & 0 \\
0 & 0 & -B_y & 0 & C_y & 0 \\
0 & B_z & 0 & 0 & 0 & C_z
\end{bmatrix},
\quad
\mathbf{k}_{ij} =
\begin{bmatrix}
-a & 0 & 0 & 0 & 0 & 0 \\
0 & -A_z & 0 & 0 & 0 & B_z \\
0 & 0 & -A_y & 0 & -B_y & 0 \\
0 & 0 & 0 & -t & 0 & 0 \\
0 & 0 & B_y & 0 & D_y & 0 \\
0 & -B_z & 0 & 0 & 0 & D_z
\end{bmatrix}
\tag{6}
$$

$$
\mathbf{k}_{jj} =
\begin{bmatrix}
a & 0 & 0 & 0 & 0 & 0 \\
0 & A_z & 0 & 0 & 0 & -B_z \\
0 & 0 & A_y & 0 & B_y & 0 \\
0 & 0 & 0 & t & 0 & 0 \\
0 & 0 & B_y & 0 & C_y & 0 \\
0 & -B_z & 0 & 0 & 0 & C_z
\end{bmatrix}
\tag{7}
$$

です。

## 5. 材端の回転ばね

### 5.1 考え方

`EJNT` で材端に回転ばねを与えると、節点と部材の端のあいだに、曲げの回転ばねが 1 つ直列に入ります（図 2）。ばねは曲げの面ごとに、i 端と j 端に 1 つずつ置けます。

- 値が空欄：剛接（ばね無し）
- 値が 0：ピン
- 値が正：その剛性の回転ばね（半剛接合）

<figure>
<svg viewBox="0 0 560 120" width="520" role="img" aria-label="材端の回転ばね">
  <circle cx="70" cy="60" r="6" fill="#333"/><circle cx="490" cy="60" r="6" fill="#333"/>
  <text x="46" y="92" font-size="13">節点 i</text><text x="468" y="92" font-size="13">節点 j</text>
  <circle cx="110" cy="60" r="13" fill="none" stroke="#c0392b" stroke-width="2.2"/>
  <circle cx="450" cy="60" r="13" fill="none" stroke="#c0392b" stroke-width="2.2"/>
  <line x1="76" y1="60" x2="97" y2="60" stroke="#333" stroke-width="2"/>
  <line x1="463" y1="60" x2="484" y2="60" stroke="#333" stroke-width="2"/>
  <line x1="123" y1="60" x2="437" y2="60" stroke="#4b5d70" stroke-width="5"/>
  <text x="92" y="34" font-size="13" fill="#c0392b">ばね k（i 端）</text><text x="408" y="34" font-size="13" fill="#c0392b">ばね k（j 端）</text>
  <text x="240" y="48" font-size="13" fill="#4b5d70">部材（式 (3)）</text>
  <text x="128" y="92" font-size="12" fill="#555">部材の端の回転（内部の自由度）</text>
</svg>
<figcaption>図 2　材端の回転ばねを持つ要素（1 つの曲げの面）</figcaption>
</figure>

### 5.2 静的縮約

1 つの曲げの面について、節点の 4 自由度に、ばねの内側の「部材の端の回転」を内部の自由度として加えます。部材の剛性（式 (3) または (4)）は部材の端の回転に、ばねの剛性は節点の回転と部材の端の回転のあいだに足します。ばね 1 つの寄与は、節点の回転と部材の端の回転を並べて

$$
k \begin{bmatrix} 1 & -1 \\ -1 & 1 \end{bmatrix}
$$

です。こうして作った剛性を、節点の自由度（添字 e）と内部の自由度（添字 i）に分け、内部の自由度を消去します。

$$
\mathbf{k}_{\text{縮約}} = \mathbf{K}_{ee} - \mathbf{K}_{ei} \, \mathbf{K}_{ii}^{-1} \, \mathbf{K}_{ie}
\tag{8}
$$

これが、ばねを含む要素の、その面の 4 × 4 の剛性です。せん断変形を含んだまま厳密に直列ばねを表します。ピン（$k = 0$）もこの式で扱えます。

### 5.3 確かめに使える閉じた形

縮約の結果は、次の形と一致します。

**一端ピン（他端は剛接）。** 並進の剛性と、剛接の側の回転の剛性は

$$
k_{uu} = \frac{3 E I}{L^3 \left( 1 + \Phi / 4 \right)}, \qquad
k_{\theta\theta} = \frac{3 E I}{L \left( 1 + \Phi / 4 \right)}
\tag{9}
$$

になり、ピンの側の回転の行と列は 0 です。$\Phi = 0$ なら、よく知られた $3EI/L^3$、$3EI/L$ です。

**両端にばね。** 両端の回転 $(\theta_i, \theta_j)$ と材端モーメント $(M_i, M_j)$ の関係は、柔性（たわみやすさ）の足し算で書けます。

$$
\begin{bmatrix} M_i \\ M_j \end{bmatrix}
=
\begin{bmatrix}
\dfrac{L}{3EI} + \dfrac{1}{G A_s L} + \dfrac{1}{k_i} & -\dfrac{L}{6EI} + \dfrac{1}{G A_s L} \\[10pt]
-\dfrac{L}{6EI} + \dfrac{1}{G A_s L} & \dfrac{L}{3EI} + \dfrac{1}{G A_s L} + \dfrac{1}{k_j}
\end{bmatrix}^{-1}
\begin{bmatrix} \theta_i \\ \theta_j \end{bmatrix}
\tag{10}
$$

対角の 3 つの項は、順に、部材の曲げ、部材のせん断、ばねの柔性です。ばねの無い側は $1/k = 0$ とします。

### 5.4 接合度 λ による表現

せん断変形が無い（$\Phi = 0$）ときは、ばねを無次元の「接合度」$\lambda$ で表した式が使えます。

$$
\gamma = \frac{k L}{E I}, \qquad \lambda = \frac{\gamma}{\gamma + 6}
\tag{11}
$$

$\lambda = 1$ が剛接、$\lambda = 0$ がピンです。i 端、j 端の接合度を $\lambda_i, \lambda_j$ とすると、$z$ 軸まわりの曲げの代表的な成分は

$$
\begin{aligned}
k_{1,1} &= \frac{6 E I_z}{L^3} \cdot \frac{\lambda_i + \lambda_j + 4 \lambda_i \lambda_j}{1 + \lambda_i + \lambda_j}, &
k_{1,5} &= \frac{6 E I_z}{L^2} \cdot \frac{\lambda_i (1 + 2 \lambda_j)}{1 + \lambda_i + \lambda_j}, \\[8pt]
k_{5,5} &= \frac{6 E I_z}{L} \cdot \frac{\lambda_i (1 + \lambda_j)}{1 + \lambda_i + \lambda_j}, &
k_{5,11} &= \frac{6 E I_z}{L} \cdot \frac{\lambda_i \lambda_j}{1 + \lambda_i + \lambda_j}
\end{aligned}
\tag{12}
$$

です。両端剛接（$\lambda_i = \lambda_j = 1$）で $12EI/L^3$、$6EI/L^2$、$4EI/L$、$2EI/L$ に戻ります。

プログラムは、ばねの無い面にはこの形に $\Phi$ の補正を掛けた式（$\lambda = 1$ なので式 (3)、(4) と同じ）を使い、ばねのある面は式 (8) の縮約で作り直します。式 (12) は $\Phi = 0$ の式で、これに $1/(1+\Phi)$ を掛けるだけでは、ばねとせん断変形が両方あるときに厳密にならないためです（9.3 節に数値の差を示します）。

## 6. 材端の軸ばね

`EJNT` の `Ni`、`Nj` に値を入れると、材端に軸方向のばねが部材と直列に入ります。軸の剛性は、柔性の足し算で

$$
k_{\text{軸}} = \left( \frac{L}{EA} + \frac{1}{N_i} + \frac{1}{N_j} \right)^{-1}
\tag{13}
$$

です。式 (1) の $EA/L$ をこの値に置き換えます。空欄の側は剛（$1/N = 0$）です。ねじりにはばねを置けません。

## 7. 座標変換

局所座標の変位 $\mathbf{u}_{\text{局所}}$ と全体座標の変位 $\mathbf{u}$ は、変換マトリックス $\mathbf{T}$ で結びます。

$$
\mathbf{u}_{\text{局所}} = \mathbf{T} \mathbf{u}, \qquad
\mathbf{T} =
\begin{bmatrix}
\mathbf{R} & & & \\
& \mathbf{R} & & \\
& & \mathbf{R} & \\
& & & \mathbf{R}
\end{bmatrix}
\tag{14}
$$

$\mathbf{R}$ は 3 × 3 で、各行が局所の $x, y, z$ 軸の向き（全体座標での単位ベクトル）です。$\mathbf{R} = \mathbf{R}_\beta \mathbf{R}_0$ と、2 つの回転の積で作ります。

材軸の方向余弦を $(l, m, n)$、$\lambda_{xy} = \sqrt{l^2 + m^2}$ とすると、鉛直でない部材では

$$
\mathbf{R}_0 =
\begin{bmatrix}
l & m & n \\[2pt]
-m / \lambda_{xy} & l / \lambda_{xy} & 0 \\[2pt]
-l n / \lambda_{xy} & -m n / \lambda_{xy} & \lambda_{xy}
\end{bmatrix},
\qquad
\mathbf{R}_\beta =
\begin{bmatrix}
1 & 0 & 0 \\
0 & \cos\beta & \sin\beta \\
0 & -\sin\beta & \cos\beta
\end{bmatrix}
\tag{15}
$$

です。鉛直な部材（$\lambda_{xy} = 0$）では、式 (15) の $\mathbf{R}_0$ の代わりに

$$
\mathbf{R}_0 =
\begin{bmatrix}
0 & 0 & n \\
n & 0 & 0 \\
0 & 1 & 0
\end{bmatrix}
$$

を使い、β には入力の `Beta` に、上向きの部材で −90°、下向きの部材で +90° を加えた角度を使います。2.2 節の鉛直な部材の規則は、この結果です。

全体座標での要素剛性は

$$
\mathbf{k}_{\text{全体}} = \mathbf{T}^{\mathsf T} \, \mathbf{k} \, \mathbf{T}
\tag{16}
$$

です。

## 8. 全体剛性と部材端力

### 8.1 全体剛性

全体剛性 $\mathbf{K}$ は、各要素の $\mathbf{k}_{\text{全体}}$ を、その要素の節点の自由度の位置に足し込んで作ります。線材のほかに、次の要素が同じ $\mathbf{K}$ に足されます。

| 要素 | レコード | 剛性の説明 |
| --- | --- | --- |
| シェル要素 | `SHEL` | シェル要素 理論マニュアル |
| 水平構面の膜要素 | `DMEM` | 3 節点の面内要素（定ひずみ三角形） |
| 耐力壁 | `WWLL` | 壁の剛性に相当するばね（ブレース、せん断パネル、壁エレメント） |

連立方程式を解く前に、次の 2 つの処理をします。静的解析、固有値解析、時刻歴応答解析で共通です。

- **剛床（`DIAP`）など**：従属する自由度を、代表する自由度で $\mathbf{u} = \mathbf{T}_c \mathbf{u}_r$ と表し、$\mathbf{T}_c^{\mathsf T} \mathbf{K} \mathbf{T}_c$ に縮めます。
- **支点（`CONS`）**：固定した自由度の行と列を切り離し、対角に正の値を置きます。その自由度の変位は 0 になります。

### 8.2 部材荷重

部材の途中にかかる荷重（`ELOD`、`ALOD`、`GLOD` など）は、両端固定の梁の固定端力から等価な節点力に直します。材端に回転ばねやピンがある要素では、5.2 節と同じ縮約を荷重にも行い、ばねを通した値に直します。たとえばピンの端では、固定端モーメントは 0 になり、そのぶんせん断力が配り直されます。

### 8.3 部材端力

解いた節点変位 $\mathbf{u}$ から、要素の材端力を局所座標で求めます。

$$
\mathbf{f} = \mathbf{k} \, \mathbf{T} \, \mathbf{u} - \mathbf{f}_{\text{荷重}}
\tag{17}
$$

$\mathbf{f}_{\text{荷重}}$ は 8.2 節の等価な節点力（局所座標）です。$\mathbf{k}$ はばねを取り込んだ後の剛性なので、ばねのある端のモーメントも、この式でそのまま得られます。結果ファイルに書くときは、断面力の符号の約束（i 端と j 端で同じ向きを正とする）に直します。

## 9. 数値例

次の部材で、式の値とプログラムの値を比べます。

| 量 | 値 |
| --- | --- |
| 材料 | $E = 10000$ N/mm²、$G = 625$ N/mm² |
| 断面 | 長方形、幅 120 mm × せい 300 mm |
| 部材長 | $L = 4$ m（水平、β = 0） |
| $A$ | 36000 mm² |
| $I_y$、$I_z$ | $2.70 \times 10^{8}$ mm⁴、$4.32 \times 10^{7}$ mm⁴ |
| $A_{sy} = A_{sz}$ | 30000 mm² |
| $J$ | $1.726 \times 10^{8}$ mm⁴ |

### 9.1 剛接の要素剛性

式 (2) から $\Phi_z = 0.1080$（せいの方向）、$\Phi_y = 0.0173$（幅の方向）です。式 (6) の記号の値は次のとおりで、プログラムの要素剛性と 12 × 12 の全成分が一致します。

| 記号 | 式 | 値 |
| --- | --- | --- |
| $a$ | $EA/L$ | 90000 kN/m |
| $t$ | $GJ/L$ | 26.97 kNm/rad |
| $A_y$ | $12EI_y / (L^3 (1+\Phi_z))$ | 456.9 kN/m |
| $B_y$ | $6EI_y / (L^2 (1+\Phi_z))$ | 913.8 kN/rad |
| $C_y$ | $(4+\Phi_z) EI_y / (L (1+\Phi_z))$ | 2502.6 kNm/rad |
| $D_y$ | $(2-\Phi_z) EI_y / (L (1+\Phi_z))$ | 1152.6 kNm/rad |
| $A_z$ | $12EI_z / (L^3 (1+\Phi_y))$ | 79.62 kN/m |
| $B_z$ | $6EI_z / (L^2 (1+\Phi_y))$ | 159.25 kN/rad |
| $C_z$ | $(4+\Phi_y) EI_z / (L (1+\Phi_y))$ | 426.50 kNm/rad |
| $D_z$ | $(2-\Phi_y) EI_z / (L (1+\Phi_y))$ | 210.50 kNm/rad |

せん断変形を無視すると $12EI_y/L^3 = 506.3$ kN/m なので、この部材ではせん断変形で約 10 % やわらかくなっています。

### 9.2 片持ち梁の先端のたわみ

i 端を固定し、j 端に下向き 10 kN をかけます。

$$
\delta = \frac{P L^3}{3 E I_y} + \frac{P L}{G A_{sz}} = 79.012 + 2.133 = 81.146 \text{ mm}
$$

プログラムの結果は 81.146 mm で、一致します。

### 9.3 材端のばね

$y$ 軸まわりの曲げ（せいの方向）で、材端の条件を変えたときの剛性です。

| 材端の条件 | 成分 | 式の値 | プログラム |
| --- | --- | --- | --- |
| j 端ピン | $k_{2,2}$（式 (9)） | 123.24 kN/m | 123.24 kN/m |
| j 端ピン | $k_{4,4}$（式 (9)） | 1971.8 kNm/rad | 1971.8 kNm/rad |
| 両端 2000 kNm/rad | $k_{4,4}$（式 (10)） | 1049.3 kNm/rad | 1049.3 kNm/rad |
| 両端 2000 kNm/rad | $k_{4,10}$（式 (10)） | 243.36 kNm/rad | 243.36 kNm/rad |
| i 端 500 kNm/rad | $k_{4,4}$（式 (10)） | 416.74 kNm/rad | 416.74 kNm/rad |
| i 端 500 kNm/rad | $k_{10,10}$（式 (10)） | 2060.2 kNm/rad | 2060.2 kNm/rad |

両端 2000 kNm/rad の場合、接合度は $\lambda = 0.331$ です。並進の剛性 $k_{2,2}$ は、プログラム（縮約）で 161.59 kN/m です。せん断変形を無視した式 (12) では 167.36 kN/m（約 4 % 大きい）、それに $1/(1+\Phi_z)$ を掛けると 151.05 kN/m（約 7 % 小さい）で、どちらも厳密な値とは合いません。

### 9.4 材端の軸ばね

i 端に 50 kN/mm の軸ばねを置くと、式 (13) から軸の剛性は 32.14 kN/mm になります（ばね無しは 90 kN/mm）。プログラムの値と一致します。

## 10. 扱っていないもの

- **剛域**：節点から部材の端までを剛とする処理はありません。部材長は節点間の距離です。
- **偏心**：部材の図心は節点を結ぶ線上にあるものとします。
- **幾何剛性**：静的解析（`stb solve`）と固有値解析には入りません。軸力による剛性の変化（P-Δ）は、荷重増分解析と時刻歴応答解析のオプション（`--pdelta`）で考慮します。
- **そりねじり**：ねじりはサン・ブナンのねじりだけです。
- **変断面**：要素の中で断面は一定です。
- **材料の非線形**：要素そのものは弾性です。降伏は、材端に置く非線形ばね（`NLEJ`、`NLAX`）で表します。

## 11. 参考文献

- J. S. Przemieniecki, *Theory of Matrix Structural Analysis*, McGraw-Hill, 1968.（せん断変形を含む梁の剛性）
- 藤井・松本, Excel-FEM, 2021.（接合度 λ による半剛接合の式。プログラム中の出典の記載による）
- J. M. Gere, S. P. Timoshenko, *Mechanics of Materials*, 2nd ed.（せん断の形状係数）
