% cell arrays inside cell arrays: literals, c{i}{j}, display; regexp 'tokens' (one cell per match); c{k} = v past the end grows c
c = {{'a', 'bb'}, {'c'}};
disp(c{2}{1}); disp(numel(c{1})); x = c{1}; disp(x{2})
for k = 1:numel(c)
  fprintf('%d ', numel(c{k}));
end
fprintf('\n');
s = 'a=1, bb=22, ccc=333';
t = regexp(s, '(\w+)=(\d+)', 'tokens');
fprintf('%d matches\n', numel(t));
for k = 1:numel(t)
  fprintf('%s -> %s\n', t{k}{1}, t{k}{2});
end
t
x = t{2};
disp(x{2})
u = regexp('none here', '(\d)', 'tokens'); disp(numel(u))
c = {{'p', 'q'}, {'r'}};
c{3} = {'s', 't', 'u'};
disp(numel(c)); disp(c{3}{3})
c
c = {'p', 'q'};
c{3} = 'u';
disp(numel(c))
disp(c{3})
