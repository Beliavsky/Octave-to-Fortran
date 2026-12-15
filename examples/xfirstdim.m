% reductions of a matrix work along its first dimension that is not 1 (a matrix of
% one row is reduced along the row); a variable that is a row in one place and a
% column in another is a matrix of one row or column, reduced as a vector
function xfirstdim()
  one_row();
  for k = 1:2
    x = pick(k);
    fprintf('%g %g\n', total(x), norm(x));
  end
end
function v = pick(k)
  if (k == 1)
    v = [1 2 3];
  else
    v = [4; 5];
  end
end
function s = total(x)
  s = sum(x);
end

function one_row(r)
if nargin < 1, r = 1; end
v = zeros(r, 5); v(1, :) = [3 1 4 1 5];
fprintf('%g ', sum(v), prod(v), max(v), min(v), mean(v), any(v > 4), all(v > 0)); fprintf('\n');
fprintf('%g ', cumsum(v)); fprintf('\n');
fprintf('%g ', cumprod(v)); fprintf('\n');
fprintf('%g ', sort(v)); fprintf('\n');
[m, i] = max(v); fprintf('%g %g\n', m, i);
[m, i] = min(v); fprintf('%g %g\n', m, i);
[s, i] = sort(v); fprintf('%g ', s, i); fprintf('\n');
disp(size(diff(v)))
fprintf('%g ', median(v), std(v), var(v), mode(v)); fprintf('\n');
disp(size(sum(v))); disp(size(cumsum(v))); disp(size(sort(v)));
end
