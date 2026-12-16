% arrayfun with 'UniformOutput' (false: a cell of the results)
c = arrayfun(@(k) 1:k, 1:3, 'UniformOutput', false);
disp(numel(c)); disp(c{3})
s = arrayfun(@(k) sprintf('n%d', k), [4 5], 'UniformOutput', false);
fprintf('%s %s\n', s{:});
v = arrayfun(@(x) x^2, [1 2 3], 'UniformOutput', true); disp(v)
c
