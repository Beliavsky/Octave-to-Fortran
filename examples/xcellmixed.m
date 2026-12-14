% cellfun queries over cell arrays whose elements have different types
c = {[], 1, '', 'ab', [1 2 3], [1 2; 3 4]};
disp(cellfun(@isempty, c))
disp(cellfun(@numel, c))
disp(cellfun(@length, c))
disp(cellfun(@ischar, c))
disp(cellfun(@isnumeric, c))
disp(cellfun('isscalar', c))
y = cellfun(@isempty, {[], 1, ''}); disp(y)
