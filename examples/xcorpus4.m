% more features found by translating John Burkardt's Octave codes
1;
function v = memory(i, v)
  % [] passed for a parameter that is only replaced whole
  persistent saved;
  if i < 0
    v = saved;
  else
    saved = v;
  end
end

memory(1, 2.5);
fprintf('%g\n', 2 * memory(-1, []));
% num2str of a matrix: a character matrix
s = num2str([0 0; 3 0; 2.5 0.8660254]);
disp(s)
% if on an empty array is false
x = [];
if x > 1, disp('yes'), else, disp('no'), end
% n = fprintf(...) counts the bytes written
n = fprintf('abc %d\n', 42);
disp(n)
% reshape with [] for one dimension
disp(reshape(1:6, 2, []))
% arrayfun over two arrays
disp(arrayfun(@(a, b) a * b + 1, [1 2 3], [10 20 30]))
% small matrices and polynomials
disp(toeplitz([1 2 3], [1 5 6]))
disp(poly([1 2 3]))
disp(setxor([1 2 3 4], [3 4 5]))
fprintf('%.10f\n', rcond([4 1; 2 3]));
% accumarray sums values by subscript
disp(accumarray([1; 3; 1; 2], [10; 20; 30; 40])')
% a Delaunay triangulation covers the convex hull
px = [0 1 0 1 0.5];
py = [0 0 1 1 0.5];
t = delaunay(px, py);
disp(size(t))
k = dsearchn([px' py'], t, [0.1 0.1; 0.9 0.8]);
disp(k')
% least squares with a rank-deficient matrix: the minimum-norm solution
A = [1 2; 2 4; 3 6];
fprintf('%.6f\n', A \ [1; 2; 3]);
% dot along the rows
disp(dot([1 2; 3 4], [1 2; 3 4], 2)')
