% cell arrays
names = {'alpha', 'beta', 'gamma'};
for i = 1:numel(names)
  fprintf('%d: %s (%d letters)\n', i, names{i}, length(names{i}));
end
fprintf('%s\n', names{:});
joined = strjoin(names, ', ')
parts = strsplit('a,bb,ccc', ',')
lens = cellfun(@length, parts)
up = cellfun(@upper, names, 'UniformOutput', false)
names{end+1} = 'delta';
n = numel(names)
idx = find(strcmp(names, 'beta'))
if ismember('gamma', names)
  disp('gamma found')
end
sorted = sort({'pear', 'apple', 'fig'})
data = {};
for k = 1:3
  data{k} = 1:k;
end
data
s = 0;
for k = 1:numel(data)
  s = s + sum(data{k});
end
s
mixed = {1, 'two', [3 3 3]}
words = [names{:}]
c = cell(1, 3);
c{2} = 'filled';
c
isempty(c{1})
