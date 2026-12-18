% sparse matrices stored by columns: assembly with a(i,j) = a(i,j) + v, element reads
% and writes (a zero removes the entry), A*x, A', A + B, s*A, A/s, size, nnz, full,
% a sparse argument and result of a function; a large banded system solved in its band
function xsparse()
  n = 6;
  a = sparse([], [], [], n, n, 3*n);
  for i = 1:n
    a(i,i) = a(i,i) + 4;
    if i > 1
      a(i,i-1) = a(i,i-1) - 1;
    end
    if i < n
      a(i,i+1) = -1.5;
    end
  end
  disp(nnz(a)); disp(size(a)); disp(size(a, 1)); disp(issparse(a))
  x = (1:n)';
  y = a * x;
  fprintf('%.17g\n', y);
  c = a' + 2 * a - a / 4;
  fprintf('%g ', full(c(2, :))); fprintf('\n');
  disp(full(a(3, 2)))
  a = clear_row(a, 1);
  disp(nnz(a)); disp(full(a))
  d = sparse([1 2 2 1], [1 1 3 1], [5 6 7 -5]);
  disp(nnz(d)); disp(full(d))
  e = speye(3) * 2;
  disp(full(e))
  m = 30000; w = 300;
  A = sparse([1:m, 1:m-w, w+1:m], [1:m, w+1:m, 1:m-w], [4*ones(1, m), -ones(1, m-w), -ones(1, m-w)], m, m);
  s = A \ ones(m, 1);
  fprintf('%.10f %.10f\n', s(1), s(m));
end
function a = clear_row(a, k)
  for j = 1:size(a, 2)
    a(k, j) = 0.0;
  end
  a(k, k) = 1.0;
end
