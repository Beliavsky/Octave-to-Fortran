% rmfield of a scalar struct
s.a = 1; s.b = 'two'; s.c = [3 4];
t = rmfield(s, 'a');
disp(isfield(t, 'a')); disp(t.b); disp(t.c)
u = rmfield(s, {'a', 'c'});
disp(fieldnames(u){1}); disp(numfields(u))
disp(s.a)
