1. Some Non-trivial Zeros of Riemann’s ζ
To support our analytic prime counting algorithm [2], we needed the
imaginary parts of about 3 × 1010 non-trivial zeros of ζ to an absolute
precision better than 30 decimal places. We developed a new windowed
version of Booker’s rigorous L-function algorithm [1] and this paper
describes the database format of those zeros.
2. Format of Zeros Files
The directory contains
• This ﬁle as a dvi README.dvi.
• 5, 316 binary ﬁles, all with ﬁle names of the form zeros_<t>.dat.
Here <t> is the starting point up the critical line covered by this
ﬁle.
• The ﬁle md5sum.log which is the binary md5 checksum of those
.dat ﬁles. Check using the command md5sum -c md5sum.log
The ﬁrst ﬁle is zeros_14.dat (there are no zeros with imaginary part
< 14) and the last is zeros_11153546000.dat which starts at t =
11, 153, 546, 000 and ends at t = 11, 155, 646, 000. Most of the ﬁles cover
a range of t of height 2, 100, 000 but there are a few at the beginning
which are much shorter. Speciﬁcally
• zeros_14.dat for t ∈ [14, 5 000]
• zeros_5000.dat for t ∈ [5 000, 26 000]
• zeros_26000.dat for t ∈ [26 000, 236 000]
• zeros_236000.dat for t ∈ [236 000, 446 000]
Each zeros_<t>.dat ﬁle has the format:
• B - 64 bit unsigned integer - number of blocks in this ﬁle
• then for each block
– t0 - 64 bit double - starting height of this block
– t1 - 64 bit double - ﬁnishing height of this block
– N(t0 ) - 64 bit unsigned integer - number of zeros with
imaginary part in [0, t0 ]
– N(t1 ) - 64 bit unsigned integer - number of zeros with
imaginary part in [0, t1 ]
– z1 . . . zN (t1 )−N (t0 ) - 104 bit unsigned integers - the zeros (see
below)
3. Format of Zeros
Within each block, number the zeros from 1 in order of increasing
imaginary part. Each 104 bit zero zn is stored as a 64 bit unsigned
integer (the least signiﬁcant 64 bits of zn ), then a 32 bit unsigned
1

2

integer (next most signiﬁcant bits) and ﬁnally an 8 bit unsigned integer
(the most signiﬁcant bits).
Then the entry for the n’th zero zn is computed as follows:
• Let ρn be the
part
 exact imaginary


 of this zero.
P
101
−101
• Then zn = ρn − t0 −
× 2 + 0.5
zm × 2
m<n

Conversely, our approximation to ρn , the n’th zero within a block is
given by
X
ρn = t0 + 2−101
zm
m≤n

4. An Example
As an example, the ﬁrst ﬁle, zeros_14.dat starts oﬀ
• B = 1 - ﬁle contains a single block
• t0 = 14.0 - block 1 starts at t = 14.0
• t1 = 5000.0 - block 1 ends at t = 5000.0
• N(t0 ) = 0 - there are no zeros below 14
• N(t1 ) = 4520 - there are 4520 zeros below 5000
There follows 4520 zeros, each 13 bytes long.
The ﬁrst zero is stored as
• 7068519959577854170 - a 64 bit unsigned integer
• 1336613302 - a 32 bit unsigned integer
• 4 - an 8 bit unsigned integer
which is the 104 bit integer
z1 = 4 × 296 + 1336613302 × 264 + 7068519959577854170
= 341568813571635725508154851546
Thus our approximation to ρ1 is
t0 + z1 × 2−101 = 14.13472514173469 . . .
precisely.
The next zero starts with the 64 bit value 5169674830864329079,
then the 32 bit value 1692491585 ending with the 8 bit value 220 so
z2 = 220 × 296 + 1692491585 × 264 + 5169674830864329079
= 17461416712258725981254736554359.
Thus our approximation to ρ2 is
t0 + (z1 + z2 ) × 2−101 = 21.02203963877155 . . .
In all cases, the approximation will be within ±2−102 of the true
height of the zero.

3

5. Implementation Notes
Our application involves a sum over the zeros of ζ. Splitting the
database in to many (mostly) equal parts allowed us to parallelise this
task trivially. Also, storing the gaps between zeros rather than their absolute height suited the exact nature of the computation we envisaged.
Other researchers may wish to jump to random zeros or to random
heights, and a simple lookup table interface to this database might
make an undergraduate project for a Computer Science student.
For those of us (me) without access to such cheap labour, a few
comments
• The ﬁles are binary, so use the modiﬁer “rb” with C’s fopen.
• If declaring a C struct for the 13 byte zeros, be sure to include
the necessary pragma declarations to stop the compiler padding
to 8 byte boundaries.
• To get the full beneﬁt of the accuracy of these zeros demands
more than the 53 bits of precision available in IEEE doubles.
• The absolute accuracy is constant at ±2−102 . The relative accuracy therefore increases with height and is more than 134 bits
(40 decimals) at t ≈ 1.1 × 1010 .
References
[1] Andrew R. Booker. Artin’s conjecture, Turing’s method and the Riemann hypothesis. Experiment. Math., 15(4):385–407, 2006.
[2] David J. Platt. Computing Degree 1 L-functions Rigorously. PhD thesis, University of Bristol, 2011.

