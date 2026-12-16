% 2-D cell arrays: literals {a b; c d}, cell(m, n), c{i, j}, c{k} in column-major order, growth, size, numel, display
c = {1, 'ab'; [2 3], 'x'}
d = cell(2, 3); d{2, 3} = 5; d
n = {1, 2; [3 4], 5};
disp(size(n)); disp(n{2,1}); disp(n{3});
n{3, 1} = 7; disp(size(n))
t = {'a', 'bb'; 'ccc', 'd'};
for i = 1:2
  for j = 1:2
    fprintf('%s ', t{i, j});
  end
end
fprintf('\n'); disp(numel(t)); disp(t{4}); disp(size(c))
