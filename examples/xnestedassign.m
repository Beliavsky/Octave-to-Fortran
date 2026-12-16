% c{i}{j} = v: assignment into a cell array inside a cell array (copies keep their own values; growth inside)
c = {{'a', 'b'}, {'c'}};
c{1}{2} = 'B';
c{2}{3} = 'z';
d = c;
d{1}{1} = 'changed';
disp(c{1}{1}); disp(d{1}{1}); disp(numel(c{2}))
c
r = {};
for k = 1:3
  r{k} = {sprintf('item%d', k), 'x'};
end
r{2}{2} = 'y';
fprintf('%s %s\n', r{2}{1}, r{2}{2});
disp(numel(r))
