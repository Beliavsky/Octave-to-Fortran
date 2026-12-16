% () indexing of 2-D cell arrays (c(:, j), c(i, :), blocks, c(:)); cell2mat of a column cell array whose elements are scalars or columns of different kinds
c = {1, 2, 3; 4, 5, 6};
col = c(:, 2); disp(size(col)); disp(cell2mat(col)')
row = c(2, :); disp(size(row)); disp(cell2mat(row))
sub = c(1:2, 2:3); disp(size(sub))
one = c(2, 3); disp(class(one)); disp(one{1})
all = c(:); disp(size(all))
m = {'a', 1; 'b', 2};
v = cell2mat(m(:, 2)); disp(v')
