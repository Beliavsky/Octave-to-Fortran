% features found by translating John Burkardt's Octave codes
1;
function [x, it] = halve(x, n)
  % the loop variable keeps its last value after a completed loop
  for it = 1 : n
    x = x / 2;
    if x < 1e-3
      return
    end
  end
end
function v = column_of(v)
  v = v(:);
end
function d = ch_to_digit(c)
  if ( '0' <= c && c <= '9' )
    d = c - '0';
  else
    d = -1;
  end
end
function value = rot13_char(ch)
  if 65 <= ch && ch <= 77
    value = ch + 13;
  elseif 78 <= ch && ch <= 90
    value = ch - 13;
  else
    value = ch;
  end
  value = char(value);
end
function s = sq(x)
  s = x^2 - 2;
end
function c = cube(x)
  c = x^3 - 2;
end
function r = middle_square_next(s, d)
  r = s * s;
  r = floor(r / 10^d);
  r = mod(r, 10^(2*d));
end

[x, it] = halve(1, 5)
c = column_of([1 2 3])
% a matrix built row by row from x(1,:)
for i = 1:3
  m(i, 1:2) = [i, 10*i];
end
m
% a vector created by a range assignment
b(1:3) = 7
% handle variables reassigned to different functions
f = @sq;
fprintf('%.6f\n', fzero(f, [0 2]));
f = @cube;
fprintf('%.6f\n', fzero(f, [0 2]));
% characters
s = 'Hello';
codes = s + 1
upper_count = sum(s >= 'A' & s <= 'Z')
d = ch_to_digit('7')
e = ch_to_digit('x')
r = [rot13_char('A'), rot13_char('N'), rot13_char('!')]
t = 'abc';
t(end+1) = 'd'
t(6) = 'f';
length(t)
char([72 105])
% integers beyond 32 bits
fprintf('%d %d\n', 2^53, 9388645795842076);
fprintf('%d\n', middle_square_next(47483647, 4));
% matrix functions
magic(4)
diag([1 2], 1)
diag(magic(3), -1)
bitget(13, 1:4)
[bitand(12, 10), bitor(12, 10), bitxor(12, 10), bitshift(3, 2)]
% linear indexing with a range
A = magic(4);
A(2:3)
A([1 16]) = 0;
A(1, :)
% a solver for nonlinear systems
z = fsolve(@(z) [z(1)^2 + z(2)^2 - 4; z(1) - z(2)], [1; 0.5]);
fprintf('%.5f %.5f\n', z(1), z(2));
