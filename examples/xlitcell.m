% a cell array of literals of different kinds, read with literal indices: c{2}, c{1:2}, c{:}
rec = {'Alice', 34, [1.5 2.5]};
disp(rec{1}); disp(rec{2} + 1); disp(rec{3})
fprintf('%s is %d\n', rec{1:2})
fprintf('%s is %d years\n', rec{1}, rec{2});
args = {'x', 3};
fprintf('%s=%d\n', args{:});
disp(numel(rec))
